"""Rearrange reviewed polling place tables into the definition's columns.

The file is judged as published. These functions only produce the corrected rows, and fail
when the file no longer has the reviewed form.
"""

import re

from municipalities import judge

NAGOYA_COLUMNS = ("投票区", "区域", "投票所")
NAKA_COLUMNS = ("区域", "区域(番・号)", "投票所", "投票所所在地", "投票区名")
# 名称(○○区…): parentheses inside the name (旧校舎) are not an address
WARD_ADDRESS = re.compile(r"(.+?)\s*[（(]([^()（）\d\s区]{1,3}区[^()（）]+)[）)]")
DISTRICT = re.compile(r"第[0-9]+投票区")


def _table(rows: list[list[str]], names: tuple[str, ...]) -> list[list[str]]:
    """The cells of the named columns, below a header in the first line."""
    lines = [row for row in rows if any(cell.strip() for cell in row)]
    header = [judge.normalize(cell) for cell in lines[0]] if lines else []
    wanted = [judge.normalize(name) for name in names]
    if any(header.count(name) != 1 for name in wanted):
        raise ValueError(f"Expected the columns {', '.join(names)}")
    if any(cell.strip() for row in lines[1:] for cell in row[len(header):]):
        raise ValueError("Unexpected cells to the right of the header")
    indices = [header.index(name) for name in wanted]
    return [[row[i].strip() if i < len(row) else "" for i in indices] for row in lines[1:]]


def _naka(rows: list[list[str]]) -> list[list[str]]:
    """Naka ward lists every block. One row per polling place, its blocks joined in 説明."""
    places: dict[str, tuple[str, str]] = {}
    areas: dict[str, dict[str, list[str]]] = {}
    for area, block, name, address, district in _table(rows, NAKA_COLUMNS):
        if not (name and address and district):
            raise ValueError("Missing a name, address or district in the Naka ward file")
        place = (name, address if address.startswith("中区") else f"中区{address}")
        if places.setdefault(district, place) != place:
            raise ValueError(f"Multiple polling places for {district}")
        areas.setdefault(district, {}).setdefault(area, []).append(block)

    def text(area, blocks):
        numbered = [b for b in blocks if b != "全域"]
        whole = [area] if len(numbered) < len(blocks) else []
        return ",".join(whole + ([f"{area}({','.join(numbered)})"] if numbered else []))

    return [[district, ",".join(text(*a) for a in areas[district].items()), *place]
            for district, place in places.items()]


def nagoya(rows: list[list[str]]) -> list[list[str]]:
    """One of Nagoya's 16 ward files. Fifteen write the address in parentheses after the name."""
    header = {judge.normalize(cell) for row in rows[:1] for cell in row}
    if header.intersection(map(judge.normalize, set(NAKA_COLUMNS) - set(NAGOYA_COLUMNS))):
        body = _naka(rows)
    else:
        body = []
        for district, area, place in _table(rows, NAGOYA_COLUMNS):
            match = WARD_ADDRESS.fullmatch(place)
            if not match:
                raise ValueError(f"Expected an address in parentheses after the name: {place}")
            body.append([district, area, match[1], match[2]])
    return [["投票区名", "説明", "名称", "連結表記"], *body]


def tokunoshima(rows: list[list[str]]) -> list[list[str]]:
    """Tokunoshima's venues, with the districts from the report appended below them.

    Only the names and addresses are the town's. The other cells are the definition's examples.
    """
    if not rows:
        raise ValueError("No rows in the Tokunoshima polling place file")
    header, *body = rows
    name_index, address_index = (header.index(name) for name in ("名称", "所在地_連結表記"))
    venues = {}
    for row in body:
        if len(row) <= max(name_index, address_index):
            continue
        name, address = row[name_index].strip(), row[address_index].strip()
        if not name or not address:
            continue
        key = judge.normalize(name)
        if key in venues or "徳之島町" not in judge.normalize(address):
            raise ValueError("Expected unique Tokunoshima venues with local addresses")
        venues[key] = (name, address)

    first_cells = [judge.normalize(row[0]) if row else "" for row in body]
    districts = {}
    for district, venue in zip(first_cells, first_cells[1:]):
        if not DISTRICT.fullmatch(district):
            continue
        if district in districts or venue in districts.values() or venue not in venues:
            raise ValueError("Expected a unique venue for each Tokunoshima polling district")
        districts[district] = venue
    if not districts or set(districts.values()) != venues.keys():
        raise ValueError("Tokunoshima polling districts and venue names do not agree")
    return [["名称", "連結表記", "投票区名"],
            *[[*venues[venue], district] for district, venue in districts.items()]]


LAYOUTS = {"nagoya_polling": nagoya, "tokunoshima_polling": tokunoshima}
