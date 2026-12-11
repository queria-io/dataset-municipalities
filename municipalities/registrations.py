"""Read existing registrations and independent additions by prefecture."""

import csv
from pathlib import Path


def read_registrations(root: Path) -> list[dict]:
    with (root / "municipalities.csv").open(encoding="utf-8", newline="") as source:
        rows = {row["lg_code"]: row for row in csv.DictReader(source)}

    # Keep existing catalog assignments. A municipality already registered without
    # a catalog can gain one from its prefecture's standard open data inventory.
    for path in sorted((root / "registrations").glob("*.csv")):
        with path.open(encoding="utf-8", newline="") as source:
            for row in csv.DictReader(source):
                code = row["lg_code"]
                if code[:2] != path.stem:
                    raise ValueError(f"{path}: municipality {code} belongs to another prefecture")
                if not rows.get(code, {}).get("portal"):
                    rows[code] = row

    return list(rows.values())
