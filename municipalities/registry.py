"""The municipalities and their dataset names.

names.csv: every municipality and the name of its Queria dataset (scripts/names.py)
municipalities.csv: the municipalities built, and the catalog that holds their files
"""

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(name: str) -> list[dict]:
    with open(ROOT / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def names() -> list[dict]:
    return _read("names.csv")


def targets() -> list[dict]:
    """The municipalities built, with lg_code, name, prefecture, dataset, portal and portal_organization."""
    by_code = {n["lg_code"]: n for n in names()}
    return [by_code[t["lg_code"]] | t for t in _read("municipalities.csv")]
