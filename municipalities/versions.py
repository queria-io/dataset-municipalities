"""The published versions of a dataset on data.queria.io (FDL v2)."""

import json
import re
from pathlib import Path
from typing import NamedTuple
from urllib.request import Request, urlopen

PUBLIC_DATASETS = "https://data.queria.io/datasets/queria"
USER_AGENT = "queria-build/municipalities"
COMMIT = re.compile("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class Version(NamedTuple):
    id: str
    parent: str | None
    catalog: str
    data_path: str


def check_id(value: str) -> str:
    if not COMMIT.fullmatch(value):
        raise ValueError(f"not a version ID: {value}")
    return value


def read(url: str) -> dict:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def version(dataset: str, commit: str | None = None) -> Version:
    """Read a catalog from the package index, including legacy commit paths."""
    root = f"{PUBLIC_DATASETS}/{dataset}"
    if commit is not None:
        check_id(commit)
    entries = [r for r in read(f"{root}/datapackage.json")["resources"] if "fdl:commit" in r
               and (commit is None or r["fdl:commit"] == commit)]
    if not entries:
        raise ValueError(f"{dataset}: no published version")
    entry = entries[-1]
    commit = check_id(entry["fdl:commit"])
    legacy = f"commits/{commit}.json"
    path = entry.get("path", legacy)
    if path not in (legacy, f"datapackage-{commit}.json"):
        raise ValueError("unexpected manifest path")
    manifest = read(f"{root}/{path}")
    if manifest.get("fdl:commit", commit) != commit:
        raise ValueError("unexpected manifest commit")
    catalog = manifest["fdl:ducklakeCatalog"]
    return Version(commit, manifest.get("fdl:parent"), f"{root}/{catalog['path']}",
                   catalog.get("dataPath", f"{root}/tables/"))


def building() -> str | None:
    """The version that the running build started from (shared/scripts/build_v2.py)."""
    try:
        commit = json.loads(Path(".fdl/parent.json").read_bytes())["fdl:commit"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return commit if isinstance(commit, str) and COMMIT.fullmatch(commit) else None
