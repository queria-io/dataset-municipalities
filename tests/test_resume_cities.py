import json
from pathlib import Path

import pytest
import yaml

from scripts import groups, resume_cities as resume

PATHS = ["cities/akabira", "cities/ashibetsu", "cities/bibai", "cities/biei"]
PLAN = groups.batches(PATHS, 10)
RUN, SHA = 42, "a" * 40
TIMEOUT = {"annotation_level": "failure", "message": "The job has exceeded the maximum execution time of 3h0m0s"}


def job(*results, conclusion="cancelled", batch=PLAN[0]):
    slots = list(results) + ["skipped"] * (10 - len(results))
    return {
        "id": 5, "name": batch["lane"] + " / city-" + batch["key"] + " / sync",
        "run_id": RUN, "run_attempt": 1, "head_sha": SHA, "status": "completed",
        "conclusion": conclusion,
        "steps": [{"name": "Plan city targets", "conclusion": "success"}] + [
            {"name": f"Apply target {n}", "status": "completed", "conclusion": result}
            for n, result in enumerate(slots, 1)
        ],
    }


@pytest.fixture
def evidence(monkeypatch):
    monkeypatch.setattr(resume, "api", lambda path: [TIMEOUT])
    monkeypatch.setenv("GITHUB_SHA", SHA)
    monkeypatch.setenv("GITHUB_RUN_ID", str(RUN))
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")


def test_fifty_targets_no_replay_or_publishing(evidence):
    lane_of = groups.lanes()
    paths = [p for p in groups.hosted_directories() if lane_of[p.split("/")[1]] == "hokkaido"][:50]
    plan = groups.batches(paths, 10)
    jobs = [job(*(["success"] * 10), conclusion="success", batch=b) for b in plan[:-1]]
    jobs.append(job(*(["success"] * 5), "cancelled", batch=plan[-1]))
    assert resume.select(plan, jobs, RUN, SHA) == paths[45:]
    assert resume.select(PLAN, [job("failure", "success", "cancelled")], RUN, SHA) == PATHS[2:]


def test_all_slots_already_completed(evidence):
    assert resume.select(PLAN, [job(*(["success"] * 4))], RUN, SHA) == []


def test_cancelled_without_timeout_is_not_retried(evidence, monkeypatch):
    monkeypatch.setattr(resume, "api", lambda path: [
        {"annotation_level": "failure", "message": "The operation was canceled."}])
    for reason in ["cancelled", "failure", "skipped", "success"]:
        assert not resume.select(PLAN, [job("cancelled", conclusion=reason)], RUN, SHA)
    assert resume.select(PLAN, [job("timed_out", conclusion="timed_out")], RUN, SHA) == PATHS


@pytest.mark.parametrize("change", [
    {"run_attempt": 2}, {"run_id": 99}, {"head_sha": "other"}, {"status": "in_progress"},
    {"name": "coverage / sync"}, {"name": "hokkaido / city-wrong / sync"}, {"steps": []},
    {"steps": job("cancelled", "success")["steps"]}, {"steps": job("skipped")["steps"]},
    {"steps": job("cancelled")["steps"][:-1]},
])
def test_incomplete_or_contradictory_evidence_is_held(evidence, change):
    with pytest.raises((ValueError, KeyError)):
        resume.select(PLAN, [job("cancelled") | change], RUN, SHA)


def test_duplicate_job_is_held(evidence):
    with pytest.raises((KeyError, ValueError)):
        resume.select(PLAN, [job("cancelled")] * 2, RUN, SHA)


def test_pagination_and_missing_page(monkeypatch):
    first = [{"id": i} for i in range(100)]
    second = [{"id": 100}]
    monkeypatch.setattr(resume, "api", lambda path: {"total_count": 101, "jobs": first if path.endswith("=1") else second})
    assert resume.jobs(RUN) == first + second
    second.clear()
    with pytest.raises(ValueError):
        resume.jobs(RUN)


@pytest.mark.parametrize("key,value", [
    ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_EVENT_NAME", "workflow_dispatch"), ("GITHUB_REF", "refs/heads/other"),
])
def test_no_manual_recovery(evidence, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        resume.main()


def test_select_from_real_plan(evidence, monkeypatch, capsys):
    monkeypatch.setenv("RECORD_CITY_STEPS", "true")
    groups.main()
    out = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    batches = [b for lane in json.loads(out["lanes"]) for b in json.loads(lane["batches"])]
    assert sorted(p for b in batches for p in b["group"].split()) == sorted(groups.hosted_directories())
    assert all(0 < len(b["group"].split()) <= 10 for b in batches)
    assert 0 < len(batches) <= 256
    monkeypatch.setattr(resume, "jobs", lambda _: [
        job("cancelled" if "cities/bibai" in batch["group"].split() else "success",
            conclusion="cancelled" if "cities/bibai" in batch["group"].split() else "success", batch=batch)
        for batch in batches])
    monkeypatch.setattr(resume, "api", lambda path: {"object": {"sha": SHA}} if path.startswith("git/") else [TIMEOUT])
    resume.main()
    pending = json.loads(capsys.readouterr().out.strip().removeprefix("pending="))
    assert "cities/bibai" in pending and 0 < len(pending) <= 10
    monkeypatch.setattr(resume, "api", lambda _: {"object": {"sha": "other"}})
    resume.main()
    assert capsys.readouterr().out == "pending=[]\n"


def test_recovery_jobs_cannot_publish():
    jobs = yaml.safe_load(Path(".github/workflows/sync.yml").read_text())["jobs"]
    for name in ["resume-plan", "prepare"]:
        definition = jobs[name]
        assert all(value == "read" for value in definition["permissions"].values())
        assert "github.run_attempt == 1" in definition["if"] and "!cancelled()" in definition["if"]
        assert "secrets" not in str(definition) and "build-fdl" not in str(definition)
    assert jobs["prepare"]["permissions"] == {"contents": "read"}
    assert jobs["prepare"]["strategy"]["max-parallel"] == 1
    assert jobs["prepare"]["steps"][-2]["name"] == "Verify municipal sources"
    assert "GH_TOKEN" not in str(jobs["prepare"]["steps"][-2])
    upload = jobs["prepare"]["steps"][-1]
    assert upload["with"]["path"] == "${{ runner.temp }}/city.zip"
    assert upload["with"]["retention-days"] == 1
    assert upload["with"]["if-no-files-found"] == "error"
