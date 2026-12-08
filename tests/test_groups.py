import json
import subprocess
import sys


def test_a_city_of_a_catalog_that_refuses_hosted_runners_is_left_out_of_the_groups():
    out = dict(line.split("=", 1) for line in subprocess.run(
        [sys.executable, "scripts/groups.py"], capture_output=True, text=True, check=True).stdout.splitlines())
    grouped = {c for g in json.loads(out["groups"]) for c in g.split()}
    assert "cities/abiko" not in grouped and "cities/abiko" in out["local"].split()
    assert "cities/abashiri" in grouped
