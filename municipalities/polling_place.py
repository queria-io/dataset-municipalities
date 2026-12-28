"""Prepare split or town-level polling place tables for standard-column judgement."""

import re

from municipalities import judge

NAKA_COLUMNS = ("区域", "区域(番・号)", "投票所", "投票所所在地", "投票区名")
TRAILING_ADDRESS = re.compile(r"(.+?)\s*[（(]([^()（）]+)[）)]")


def _non_empty(rows: list[list[str]]) -> list[list[str]]:
    return [row for row in rows if any(cell.strip() for cell in row)]


def aggregate_naka(rows: list[list[str]]) -> list[list[str]]:
    """Collapse Nagoya Naka ward's block-level polling list into one row per polling place."""
    lines = _non_empty(rows)
    if not lines:
        return rows
    header = [judge.normalize(cell) for cell in lines[0]]
    required = [judge.normalize(name) for name in NAKA_COLUMNS]
    naka_only = [judge.normalize(name) for name in ("区域(番・号)", "投票所所在地", "投票区名")]
    if not any(name in header for name in naka_only):
        return rows
    if any(header.count(name) != 1 for name in required):
        raise ValueError("Check Nagoya Naka polling place columns")

    indices = [header.index(name) for name in required]
    by_ku: dict[str, tuple[str, str, list[tuple[str, str]]]] = {}
    for row in lines[1:]:
        area, bango, place, addr, ku = (row[i].strip() if i < len(row) else "" for i in indices)
        if not (place and addr and ku):
            raise ValueError("Missing required field in Nagoya Naka polling place row")
        address = addr if addr.startswith("中区") else f"中区{addr}"
        if ku in by_ku:
            prev_place, prev_addr, items = by_ku[ku]
            if (prev_place, prev_addr) != (place, address):
                raise ValueError(f"Multiple polling places for ward district {ku}")
            items.append((area, bango))
        else:
            by_ku[ku] = (place, address, [(area, bango)])

    out = [["投票区名", "説明", "名称", "連結表記"]]
    for ku, (place, address, items) in by_ku.items():
        by_area: dict[str, list[str]] = {}
        for area, bango in items:
            by_area.setdefault(area, []).append(bango)
        parts = []
        for area, bangos in by_area.items():
            if bangos == ["全域"]:
                parts.append(area)
            elif "全域" not in bangos:
                parts.append(f"{area}({','.join(bangos)})")
            else:
                parts.extend(area if b == "全域" else f"{area}({b})" for b in bangos)
        out.append([ku, ",".join(parts), place, address])
    return out


def split_address(rows: list[list[str]], column: str) -> list[list[str]]:
    """Split a trailing parenthesized address out of column into 名称 and 連結表記."""
    lines = _non_empty(rows)
    if not lines:
        return rows
    header = lines[0]
    normal = [judge.normalize(cell) for cell in header]
    if "名称" in normal and ("連結表記" in normal or "所在地_連結表記" in normal):
        return rows
    target = judge.normalize(column)
    if normal.count(target) != 1:
        raise ValueError(f"Expected one {column} column")
    idx = normal.index(target)

    new_header = list(header)
    new_header[idx] = "名称"
    new_header.append("連結表記")
    out = [new_header]
    for row in lines[1:]:
        if len(row) > len(header) and any(cell.strip() for cell in row[len(header):]):
            raise ValueError("Unexpected extra columns in polling place row")
        padded = list(row[:len(header)]) + [""] * max(0, len(header) - len(row))
        raw = padded[idx].strip()
        match = TRAILING_ADDRESS.fullmatch(raw)
        if not match:
            raise ValueError(f"Expected trailing parenthesized address in {column}: {raw}")
        name, address = match[1].strip(), match[2].strip()
        if not name or not address:
            raise ValueError(f"Empty name or address after splitting {column}: {raw}")
        padded[idx] = name
        out.append(padded + [address])
    return out
