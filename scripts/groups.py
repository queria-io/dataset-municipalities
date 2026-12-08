"""The cities the Apply workflow builds, in groups of 50, as GitHub Actions outputs.

A catalog that refuses GitHub's hosted runners has runner=local in portals.csv; its cities are
listed in `local` and left out of the groups.
"""

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIZE = 50


def local_cities() -> set[str]:
    local = {p["portal"] for p in csv.DictReader(open(ROOT / "portals.csv")) if p["runner"] == "local"}
    codes = {m["lg_code"] for m in csv.DictReader(open(ROOT / "municipalities.csv")) if m["portal"] in local}
    return {n["dataset"] for n in csv.DictReader(open(ROOT / "names.csv")) if n["lg_code"] in codes}


def main() -> None:
    local = local_cities()
    cities = sorted(d.name for d in (ROOT / "cities").iterdir() if d.is_dir())
    hosted = [f"cities/{c}" for c in cities if c not in local]
    groups = [" ".join(hosted[i:i + SIZE]) for i in range(0, len(hosted), SIZE)]
    print(f"groups={json.dumps(groups)}")
    print(f"local={' '.join(f'cities/{c}' for c in cities if c in local)}")


if __name__ == "__main__":
    sys.exit(main())
