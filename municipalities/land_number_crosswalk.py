"""Municipal tables linking residential addresses to recorded land numbers."""

import hashlib
import re

from municipalities import judge, read


def records(entry: dict, data: bytes, names: list[str]) -> judge.Result:
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"Crosswalk source checksum changed: {entry['url']}")
    table = (read.read_legacy_workbook(data, entry["sheet"]) if "sheet" in entry
             else read.read(data, entry["format"]))
    if table.encoding == "unknown" or not table.rows:
        raise ValueError(f"Unreadable crosswalk: {entry['url']}")
    fields = entry["fields"]
    selected = entry.get("filter", {})
    header_row = entry.get("header_row", 0)
    expected_header = entry["header"]
    if (
        len(table.rows) <= header_row
        or [judge.normalize(name) for name in table.rows[header_row]]
        != [judge.normalize(name) for name in expected_header]
    ):
        raise ValueError(f"Crosswalk header changed: {entry['url']}")
    patterns = {field: re.compile(pattern) for field, pattern in entry.get("parse", {}).items()}
    rows = []
    for source in table.rows[header_row + 1:]:
        if not any(cell.strip() for cell in source):
            continue
        if len(source) != len(expected_header):
            raise ValueError(f"Unexpected crosswalk row width: {entry['url']}")
        if any(source[index].strip() != value for index, value in selected.items()):
            continue
        row = dict.fromkeys(names)
        row.update({field: source[index].strip() or None for field, index in fields.items()})
        for field, pattern in patterns.items():
            if match := pattern.fullmatch(judge.normalize(row[field] or "")):
                row.update(match.groupdict())
        row.update(
            local_government_code=entry["lg_code"],
            reference_date=entry.get("reference_date"),
            reference_month=entry.get("reference_month"),
            land_number_basis=entry["land_number_basis"],
            source_license=entry["license"],
            _fixes=[],
        )
        rows.append(row)
    if not rows or len(rows) != entry["expected_rows"]:
        raise ValueError(f"Unexpected crosswalk row count ({len(rows)}): {entry['url']}")
    return judge.Result([], names, rows)
