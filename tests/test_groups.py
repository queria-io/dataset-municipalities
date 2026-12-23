import json
import subprocess
import sys


def test_a_city_of_a_catalog_that_refuses_hosted_runners_is_left_out_of_the_groups():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    grouped = {c for g in json.loads(out["groups"]) for c in g.split()}
    assert "cities/abiko" not in grouped and "cities/abiko" in out["local"].split()
    assert "cities/abashiri" in grouped


def test_a_city_with_a_domestic_schedule_is_left_out_of_hosted_runs_and_manual_notices():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    grouped = {city for group in json.loads(out["groups"]) for city in group.split()}
    assert "cities/tokyo_nakano" not in grouped
    assert "cities/tokyo_nakano" not in out["local"].split()
    assert "cities/nerima" in grouped


def test_a_prefecture_with_a_workflow_of_its_own_is_left_out_of_the_groups():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    grouped = {d for g in json.loads(out["groups"]) for d in g.split()}
    assert "prefectures/pref_tokyo" not in grouped | set(out["local"].split())


def test_apply_limits_timeouts_to_small_batches_and_keeps_all_targets():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    groups = [group.split() for group in json.loads(out["groups"])]
    assert 0 < len(groups) <= 256
    assert all(1 <= len(group) <= 10 for group in groups)
    local = set(out["local"].split())
    from municipalities import registry

    names = {(registry.directory(m), m["dataset"]) for m in registry.targets()}
    expected = [
        f"{parent}/{name}" for parent in ("prefectures", "cities") for name in sorted(n for p, n in names if p == parent)
        if f"{parent}/{name}" not in local | {"cities/tokyo_nakano", "prefectures/pref_tokyo"}
    ]
    assert [d for group in groups for d in group] == expected


def _plan(env: dict) -> dict:
    import os

    out = subprocess.run([sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True,
                         env={**os.environ, **env}).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


def test_a_manual_run_with_directories_builds_only_those():
    out = _plan({"DIRECTORIES": "cities/abashiri cities/abiko"})
    assert [d for g in json.loads(out["groups"]) for d in g.split()] == ["cities/abashiri"]
    assert out["local"] == "cities/abiko"
    assert out["coverage"] == "true"


def test_a_push_builds_only_the_cities_whose_files_changed(monkeypatch):
    sys.path.insert(0, "scripts")
    import groups

    before = {"cities/abashiri": {("main.py", "1")}, "cities/bibai": {("main.py", "1")}}
    after = {**before, "cities/abashiri": {("main.py", "2")}}
    monkeypatch.setattr(groups, "contents", lambda commit: after if commit == "HEAD" else before)
    monkeypatch.setattr(groups, "changed_files", lambda base: ["municipalities/catalog.py", "coverage/models/y.sql"])
    monkeypatch.setattr(groups, "changed_codes", lambda base, path: {"112071"} if path == "catalogs.csv" else set())
    dirs, coverage = groups.changed_directories("abc")
    assert dirs == {"cities/abashiri", "cities/chichibu"}
    assert coverage


def test_a_push_of_shared_code_alone_builds_no_city(monkeypatch):
    sys.path.insert(0, "scripts")
    import groups

    monkeypatch.setattr(groups, "changed_files", lambda base: ["municipalities/catalog.py"])
    monkeypatch.setattr(groups, "contents", lambda commit: {"cities/abashiri": {("main.py", "1")}})
    monkeypatch.setattr(groups, "changed_codes", lambda base, path: set())
    monkeypatch.setenv("CHANGED_BASE", "abc")
    monkeypatch.delenv("DIRECTORIES", raising=False)
    assert groups.selected() == (set(), False)


def test_a_municipality_added_to_the_registry_is_built():
    sys.path.insert(0, "scripts")
    import groups

    before = {"cities/abashiri": {("main.py", "1")}, "cities/removed": {("main.py", "1")}}
    after = {"cities/abashiri": {("main.py", "1")}, "cities/added": {("main.py", "1")}}
    assert groups.differing(before, after) == {"cities/added"}


def test_a_push_from_a_new_branch_builds_everything(monkeypatch):
    sys.path.insert(0, "scripts")
    import groups

    monkeypatch.setenv("CHANGED_BASE", "0" * 40)
    monkeypatch.delenv("DIRECTORIES", raising=False)
    assert groups.selected() == (None, True)
