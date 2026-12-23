"""The prefectures and cities the Apply workflow builds, in groups of 10, as GitHub Actions outputs.

A catalog that refuses GitHub's hosted runners has runner=local in portals.csv; its cities are
listed in `local` and left out of the groups. Datasets with a scheduled domestic build or a
workflow of their own are omitted from both outputs.

With DIRECTORIES set (a manual run), only those directories are built. With CHANGED_BASE set
(a push to main), only the prefectures and cities whose files changed since that commit are
built: a change under prefectures/<name>/ or cities/<name>/, counting the files generate.py
writes there at each commit, or a changed row of catalogs.csv or names.csv for that
municipality. A change to the shared code alone rebuilds no city; the
monthly run or a manual run rebuilds them all. `coverage` says whether to rebuild
open_data_coverage afterwards.
"""

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import registry  # noqa: E402
from municipalities.registrations import read_registrations  # noqa: E402

SIZE = 10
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
    found = [
        ROOT / registry.directory(m) / m["dataset"] for m in registry.targets()
        if m["dataset"] not in DOMESTIC_SCHEDULED | OWN_WORKFLOW
    ]
    return sorted(found, key=lambda d: (d.parent.name != "prefectures", d.name))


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


def changed_files(base: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", base, "HEAD"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    return out.splitlines()


def contents(commit: str) -> dict[str, set[tuple[str, str]]]:
    """The files of each prefecture's and city's directory at a commit, with the ones generate.py writes."""
    with TemporaryDirectory() as scratch:
        tree = Path(scratch).resolve() / "tree"
        subprocess.run(["git", "worktree", "add", "--quiet", "--detach", str(tree), commit], cwd=ROOT, check=True)
        try:
            subprocess.run([sys.executable, "scripts/generate.py"], cwd=tree, check=True)
            result: dict[str, set[tuple[str, str]]] = {}
            for parent in ("prefectures", "cities"):
                for file in (tree / parent).rglob("*"):
                    # models is a link to the models every dataset shares
                    if file.is_file() and not file.is_symlink():
                        path = file.relative_to(tree)
                        digest = hashlib.sha256(file.read_bytes()).hexdigest()
                        result.setdefault("/".join(path.parts[:2]), set()).add((path.as_posix(), digest))
            return result
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=ROOT, check=True)


def differing(before: dict, after: dict) -> set[str]:
    return {name for name, files in after.items() if files != before.get(name)}


def changed_codes(base: str, path: str) -> set[str]:
    """lg_code of the rows added or removed in a CSV whose first column is lg_code."""
    out = subprocess.run(["git", "diff", "--unified=0", base, "HEAD", "--", path], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    return {line[1:].split(",", 1)[0] for line in out.splitlines()
            if line[:1] in "+-" and not line.startswith(("+++", "---"))}


def changed_directories(base: str) -> tuple[set[str], bool]:
    files = changed_files(base)
    dirs = differing(contents(base), contents("HEAD"))
    codes = changed_codes(base, "catalogs.csv") | changed_codes(base, "names.csv")
    names = {n["lg_code"]: n["dataset"] for n in csv.DictReader(open(ROOT / "names.csv"))}
    dirs |= {f"cities/{names[c]}" for c in codes if c in names}
    return dirs, any(f.startswith("coverage/") for f in files)


def selected() -> tuple[set[str] | None, bool]:
    """The directories to build, or None for all of them, and whether to rebuild coverage."""
    if os.environ.get("DIRECTORIES", "").strip():
        return set(os.environ["DIRECTORIES"].split()), True
    base = os.environ.get("CHANGED_BASE", "").strip("0")
    if base:
        dirs, coverage = changed_directories(os.environ["CHANGED_BASE"])
        return dirs, coverage or bool(dirs)
    return None, True


def main() -> None:
    local = local_cities()
    only, coverage = selected()
    dirs = [d for d in directories() if only is None or d.relative_to(ROOT).as_posix() in only]
    hosted = [d.relative_to(ROOT).as_posix() for d in dirs if d.name not in local]
    groups = [" ".join(hosted[i:i + SIZE]) for i in range(0, len(hosted), SIZE)]
    print(f"groups={json.dumps(groups)}")
    resume = os.environ.get("RECORD_CITY_STEPS") == "true"
    print("recorded=" + ("true" if resume else "false"))
    print("batches=" + json.dumps(batches(hosted, 10 if resume else SIZE)))
    print(f"local={' '.join(f'{d.parent.name}/{d.name}' for d in dirs if d.name in local)}")
    print("coverage=" + ("true" if coverage else "false"))
    themes = sorted(
        f"themes/{d.name}" for d in (ROOT / "themes").iterdir()
        if d.is_dir() and d.name not in DOMESTIC_THEMES
    )
    print(f"themes={json.dumps(themes)}")


if __name__ == "__main__":
    sys.exit(main())
