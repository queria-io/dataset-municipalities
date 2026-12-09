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
