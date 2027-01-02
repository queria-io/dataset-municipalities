"""The datasets .github/fdl-migrations.json moves to the new FDL writer do not affect the others.

The Apply builds 10 datasets in one job, and dataset-shared reads the map before the first of them.
A malformed map stops every group of the run. An entry that does not match the declaration of its
dataset stops the other datasets of the same group too.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "shared/scripts"
MAP = Path(".github/fdl-migrations.json")
CITY = "cities/abashiri"

pytestmark = pytest.mark.skipif(not SCRIPTS.is_dir(), reason="dataset-shared is not checked out in shared/")


@pytest.fixture
def targets(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import migrated_targets

    return migrated_targets


def _declarations():
    """Every directory with a datapackage.json that the workflows pass to the common Apply."""
    return [p.parent.relative_to(ROOT).as_posix() for pattern in ("*", "cities/*", "prefectures/*", "themes/*")
            for p in sorted(ROOT.glob(f"{pattern}/datapackage.json"))]


def _groups():
    out = subprocess.run([sys.executable, "scripts/groups.py"], cwd=ROOT, capture_output=True, text=True, check=True)
    lanes = json.loads(dict(line.split("=", 1) for line in out.stdout.splitlines())["lanes"])
    return [b["group"].split() for lane in lanes for b in json.loads(lane["batches"])]


def _policy():
    return json.loads((SCRIPTS / "fdl_versions.json").read_text())


@pytest.fixture
def copy(tmp_path):
    """The declarations alone, so that the test can write a map of its own."""
    for d in {*_declarations(), *(d for g in _groups() for d in g)}:
        (tmp_path / d).mkdir(parents=True)
        for name in ("datapackage.json", "tabledoc.yml"):
            if (ROOT / d / name).is_file():
                shutil.copy(ROOT / d / name, tmp_path / d)
    (tmp_path / ".github").mkdir()
    return tmp_path.resolve()


def _id(root, directory):
    package = json.loads((root / directory / "datapackage.json").read_bytes())
    return package.get("id") or package["fdl:id"]


def test_one_migrated_city_changes_the_writer_of_no_other_dataset(targets, copy):
    (copy / MAP).write_text(json.dumps({CITY: _id(copy, CITY)}))
    groups = _groups()
    assert len(groups) > 1

    installs = [g for g in groups if targets.plan(copy, [copy / d for d in g], _policy())]
    assert [CITY in g for g in installs] == [True]
    assert len(installs[0]) > 1

    entries = targets.bindings(copy)
    selected = {d: targets.select(copy, copy / d, entries) for g in groups for d in g}
    assert {d: uid for d, uid in selected.items() if uid} == entries


def test_an_entry_with_the_id_of_another_city_is_refused(targets, copy):
    (copy / MAP).write_text(json.dumps({CITY: _id(copy, "cities/abiko")}))
    with pytest.raises(ValueError, match="Registered ID mismatch"):
        targets.plan(copy, [copy / CITY], _policy())


@pytest.mark.skipif(not (ROOT / MAP).exists(), reason="no dataset is registered as migrated")
def test_the_registered_datasets_match_their_declarations(targets):
    entries = targets.bindings(ROOT)
    assert entries.keys() <= set(_declarations())
    for d in _declarations():
        targets.select(ROOT, ROOT / d, entries)
    assert targets.plan(ROOT, [ROOT / d for d in entries], _policy())
