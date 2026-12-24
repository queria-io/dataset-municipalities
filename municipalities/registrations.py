"""Read municipalities.csv: the governments built, and the catalog that holds each one's files."""

import csv
from pathlib import Path


def read_registrations(root: Path) -> list[dict]:
    with (root / "municipalities.csv").open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))
