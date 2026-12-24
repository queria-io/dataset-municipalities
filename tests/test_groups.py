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
    from pathlib import Path

    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    groups = [group.split() for group in json.loads(out["groups"])]
    assert 0 < len(groups) <= 256
    assert all(1 <= len(group) <= 10 for group in groups)
    local = set(out["local"].split())
    expected = [
        d.as_posix() for parent in ("prefectures", "cities") for d in sorted(Path(parent).iterdir())
        if d.is_dir() and d.as_posix() not in local | {"cities/tokyo_nakano", "prefectures/pref_tokyo"}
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

    files = ["cities/abashiri/models/x.sql", "municipalities/catalog.py", "coverage/models/y.sql"]
    monkeypatch.setattr(groups, "changed_files", lambda base: files)
    monkeypatch.setattr(groups, "changed_codes", lambda base, *paths: {"112071"} if "catalogs.csv" in paths else set())
    dirs, coverage = groups.changed_directories("abc")
    assert dirs == {"cities/abashiri", "cities/chichibu"}
    assert coverage


def test_a_row_moved_to_another_file_is_not_a_change(tmp_path, monkeypatch):
    sys.path.insert(0, "scripts")
    import groups

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                       cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "a.csv").write_text("lg_code,portal\n112071,x\n")
    (tmp_path / "b.csv").write_text("lg_code,portal\n012131,y\n012025,z\n")
    git("add", "-A")
    git("commit", "-qm", "1")
    (tmp_path / "a.csv").write_text("lg_code,portal\n012025,new\n012131,y\n112071,x\n")
    (tmp_path / "b.csv").unlink()
    git("add", "-A")
    git("commit", "-qm", "2")
    monkeypatch.setattr(groups, "ROOT", tmp_path)
    assert groups.changed_codes("HEAD~1", "a.csv", "b.csv") == {"012025", "lg_code"}


def test_a_push_of_shared_code_alone_builds_no_city(monkeypatch):
    sys.path.insert(0, "scripts")
    import groups

    monkeypatch.setattr(groups, "changed_files", lambda base: ["municipalities/catalog.py"])
    monkeypatch.setattr(groups, "changed_codes", lambda base, *paths: set())
    monkeypatch.setenv("CHANGED_BASE", "abc")
    monkeypatch.delenv("DIRECTORIES", raising=False)
    assert groups.selected() == (set(), False)


def test_a_push_from_a_new_branch_builds_everything(monkeypatch):
    sys.path.insert(0, "scripts")
    import groups

    monkeypatch.setenv("CHANGED_BASE", "0" * 40)
    monkeypatch.delenv("DIRECTORIES", raising=False)
    assert groups.selected() == (None, True)
