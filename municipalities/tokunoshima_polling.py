"""Read Tokunoshima's facility list using the polling districts in its appended report."""

import re

from municipalities import judge


DISTRICT = re.compile(r"第[0-9]+投票区")


def records(rows: list[list[str]]) -> list[list[str]]:
    """Match venue names from the two sections and omit the copied template fields."""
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
