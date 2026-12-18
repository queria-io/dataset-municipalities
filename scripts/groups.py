"""The prefectures and cities the Apply workflow builds, in groups of 50, as GitHub Actions outputs.

A catalog that refuses GitHub's hosted runners has runner=local in portals.csv; its cities are
listed in `local` and left out of the groups. Datasets with a scheduled domestic build or a
workflow of their own are omitted from both outputs.
"""

import csv
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities.registrations import read_registrations  # noqa: E402

SIZE = 50
# These datasets are built by a dedicated schedule on a domestic machine.
DOMESTIC_SCHEDULED = {"tokyo_nakano"}
# These datasets are built by a workflow of their own (.github/workflows/pref-tokyo.yml).
OWN_WORKFLOW = {"pref_tokyo"}
DOMESTIC_THEMES = {"municipal_residential_address"}


def local_cities() -> set[str]:
    local = {p["portal"] for p in csv.DictReader(open(ROOT / "portals.csv")) if p["runner"] == "local"}
    codes = {m["lg_code"] for m in read_registrations(ROOT) if m["portal"] in local}
    return {n["dataset"] for n in csv.DictReader(open(ROOT / "names.csv")) if n["lg_code"] in codes}


def directories() -> list[Path]:
    # Prefectures first, then municipalities
    return [
        d for parent in ("prefectures", "cities") if (ROOT / parent).is_dir()
        for d in sorted((ROOT / parent).iterdir(), key=lambda d: d.name)
        if d.is_dir() and d.name not in DOMESTIC_SCHEDULED | OWN_WORKFLOW
    ]


def batches(hosted: list[str], size: int) -> list[dict]:
    result = []
    for start in range(0, len(hosted), size):
        group = " ".join(hosted[start:start + size])
        # The full list is too long for a job name. Bind each slot to its exact ordered list.
        result.append({"key": hashlib.sha256(group.encode()).hexdigest()[:20], "group": group})
    return result


def hosted_directories() -> list[str]:
    local = local_cities()
    return [d.relative_to(ROOT).as_posix() for d in directories() if d.name not in local]


def main() -> None:
    local = local_cities()
    dirs = directories()
    hosted = hosted_directories()
    groups = [" ".join(hosted[i:i + SIZE]) for i in range(0, len(hosted), SIZE)]
    print(f"groups={json.dumps(groups)}")
    resume = os.environ.get("RECORD_CITY_STEPS") == "true"
    print("recorded=" + ("true" if resume else "false"))
    print("batches=" + json.dumps(batches(hosted, 10 if resume else SIZE)))
    print(f"local={' '.join(f'{d.parent.name}/{d.name}' for d in dirs if d.name in local)}")
    themes = sorted(
        f"themes/{d.name}" for d in (ROOT / "themes").iterdir()
        if d.is_dir() and d.name not in DOMESTIC_THEMES
    )
    print(f"themes={json.dumps(themes)}")


if __name__ == "__main__":
    sys.exit(main())
