import json
import subprocess
import sys

from scripts import groups


def _groups(out: dict) -> list[str]:
    return [b["group"] for lane in json.loads(out["lanes"]) for b in json.loads(lane["batches"])]


def test_a_city_of_a_catalog_that_refuses_hosted_runners_is_left_out_of_the_groups():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    grouped = {c for g in _groups(out) for c in g.split()}
    assert "cities/abiko" not in grouped and "cities/abiko" in out["local"].split()
    assert "cities/abashiri" in grouped


def test_a_city_with_a_domestic_schedule_is_left_out_of_hosted_runs_and_manual_notices():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    grouped = {city for group in _groups(out) for city in group.split()}
    assert "cities/tokyo_nakano" not in grouped
    assert "cities/tokyo_nakano" not in out["local"].split()
    assert "cities/nerima" in grouped


def test_a_prefecture_with_a_workflow_of_its_own_is_left_out_of_the_groups():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    grouped = {d for g in _groups(out) for d in g.split()}
    assert "prefectures/pref_tokyo" not in grouped | set(out["local"].split())


def test_apply_limits_timeouts_to_small_batches_and_keeps_all_targets():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    groups = [group.split() for group in _groups(out)]
    assert 0 < len(groups) <= 256
    assert all(1 <= len(group) <= 10 for group in groups)
    local = set(out["local"].split())
    from municipalities import registry

    names = {(registry.directory(m), m["dataset"]) for m in registry.targets()}
    expected = [
        f"{parent}/{name}" for parent in ("prefectures", "cities") for name in sorted(n for p, n in names if p == parent)
        if f"{parent}/{name}" not in local | {"cities/tokyo_nakano", "prefectures/pref_tokyo"}
    ]
    assert sorted(d for group in groups for d in group) == sorted(expected)


def _plan(env: dict) -> dict:
    import os

    out = subprocess.run([sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True,
                         env={**os.environ, **env}).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


def test_a_manual_run_with_directories_builds_only_those():
    out = _plan({"DIRECTORIES": "cities/abashiri cities/abiko"})
    assert [d for g in _groups(out) for d in g.split()] == ["cities/abashiri"]
    assert out["local"] == "cities/abiko"
    assert out["coverage"] == "true"


def test_a_push_builds_only_the_cities_whose_files_changed(monkeypatch):
    sys.path.insert(0, "scripts")
    import groups

    before = {"cities/abashiri": {("main.py", "1")}, "cities/bibai": {("main.py", "1")}}
    after = {**before, "cities/abashiri": {("main.py", "2")}}
    monkeypatch.setattr(groups, "contents", lambda commit: after if commit == "HEAD" else before)
    monkeypatch.setattr(groups, "changed_files", lambda base: ["municipalities/catalog.py", "coverage/models/y.sql"])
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
    monkeypatch.setattr(groups, "contents", lambda commit: {"cities/abashiri": {("main.py", "1")}})
    monkeypatch.setattr(groups, "changed_codes", lambda base, *paths: set())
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


def test_a_catalog_is_read_by_one_lane():
    from pathlib import Path

    from municipalities.registrations import read_registrations
    from scripts import groups

    lanes = groups.lanes()
    names = {n["lg_code"]: n["dataset"] for n in groups.csv.DictReader(open("names.csv"))}
    readers = {}
    for m in read_registrations(Path(".")):
        if m["portal"]:
            host = groups.urlsplit(m["portal"].removeprefix("site+")).netloc
            readers.setdefault(host, set()).add(lanes[names[m["lg_code"]]])
    assert all(len(lane) == 1 for lane in readers.values())
    assert readers["data.bodik.jp"] == {"kyushu"}
    assert set(lanes.values()) == {name for _, name in groups.REGIONS}


def test_the_lane_does_not_depend_on_which_directories_are_built():
    whole = {b["group"]: lane["lane"] for lane in json.loads(_plan({})["lanes"]) for b in json.loads(lane["batches"])}
    lane_of = {d: lane for group, lane in whole.items() for d in group.split()}
    some = json.loads(_plan({"DIRECTORIES": "cities/otsu cities/abashiri"})["lanes"])
    assert {lane["lane"]: json.loads(lane["batches"])[0]["group"] for lane in some} == {
        lane_of["cities/otsu"]: "cities/otsu", lane_of["cities/abashiri"]: "cities/abashiri"}


def test_cities_with_a_file_registered_from_a_local_catalog():
    items = '''
    - {"lg_code": "112186", "page_url": "https://a.example/datasets/1", "url": "https://a.example/resource/1"}
    - lg_code: '122319'
      page_url: https://b.example/datasets/2
      url: https://a.example/resource/2
    - {lg_code: '131016', page_url: https://a.example/datasets/3, url: https://b.example/3.csv}
'''
    assert groups.registered_from({"https://a.example"}, items) == {"112186", "122319"}
