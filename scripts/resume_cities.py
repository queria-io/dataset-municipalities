"""Select interrupted and unstarted slots from this run, without starting another Apply."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import groups, prepare_city  # noqa: E402


def api(path: str):
    output = subprocess.check_output(["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"], timeout=30)
    return json.loads(output)


def jobs(run_id: int, get=None) -> list[dict]:
    get = get or api
    result = []
    for page in range(1, 11):
        response = get(f"actions/runs/{run_id}/attempts/1/jobs?per_page=100&page={page}")
        result.extend(response["jobs"])
        if len(result) == response["total_count"] and len({row["id"] for row in result}) == len(result):
            return result
        if len(response["jobs"]) != 100:
            break
    raise ValueError("incomplete job list")


def timed_out(job: dict) -> bool:
    if job["conclusion"] == "timed_out":
        return True
    if job["conclusion"] != "cancelled":
        return False
    annotations = api(f"check-runs/{job['id']}/annotations?per_page=100")
    return any(
        a["annotation_level"] == "failure"
        and re.fullmatch(r"The job has exceeded the maximum execution time of [0-9hms.]+", a["message"])
        for a in annotations
    )


def unfinished(steps: list[dict], paths: list[str]) -> list[str]:
    # A skipped slot can also mean a superseded push. Only accept the suffix
    # following a single interrupted target in a confirmed timeout.
    if not any(step["name"] == "Plan city targets" and step["conclusion"] == "success" for step in steps):
        raise ValueError("no confirmed target plan")
    slots = [step for step in steps if step["name"].startswith("Apply target ")]
    expected = [f"Apply target {i + 1}" for i in range(10)]
    if [step["name"] for step in slots] != expected:
        raise ValueError("missing or reordered target evidence")
    if any(step["status"] != "completed" for step in slots):
        raise ValueError("target still running")
    results = [step["conclusion"] for step in slots]
    if any(value != "skipped" for value in results[len(paths):]):
        raise ValueError("unexpected extra target")
    for index, value in enumerate(results[:len(paths)]):
        if value in ("success", "failure"):
            continue
        if value in ("cancelled", "timed_out") and all(v == "skipped" for v in results[index + 1:]):
            return paths[index:]
        raise ValueError("ambiguous interruption")
    return []


def select(plan: list[dict], records: list[dict], run_id: int, sha: str) -> list[str]:
    by_job = {f"{batch['lane']} / city-{batch['key']} / sync": batch["group"].split() for batch in plan}
    if len(by_job) != len(plan):
        raise ValueError("duplicate group")
    pending = []
    for job in records:
        if " / city-" not in job["name"] or not job["name"].endswith(" / sync"):
            continue
        paths = by_job.pop(job["name"])
        if (job["run_id"], job["run_attempt"], job["head_sha"], job["status"]) != (run_id, 1, sha, "completed"):
            raise ValueError("wrong run, attempt, revision or status")
        if timed_out(job):
            pending.extend(unfinished(job["steps"], paths))
    if by_job or len(set(pending)) != len(pending) or len(pending) > 256:
        raise ValueError("incomplete plan, duplicate target or matrix limit exceeded")
    return pending


def main() -> None:
    if (os.environ["GITHUB_RUN_ATTEMPT"] != "1" or os.environ["GITHUB_REF"] != "refs/heads/main"
            or os.environ["GITHUB_EVENT_NAME"] not in ("push", "schedule")):
        raise ValueError("not an initial automatic run on main")
    run_id, sha = int(os.environ["GITHUB_RUN_ID"]), os.environ["GITHUB_SHA"]
    if api("git/ref/heads/main")["object"]["sha"] != sha:
        print("pending=[]")
        return
    paths = groups.hosted_directories()
    candidates = select(groups.batches(paths, 10), jobs(run_id), run_id, sha)
    pending = [p for p in candidates if prepare_city.eligible(p)]
    for path in set(candidates) - set(pending):
        print(f"Manual check required: {path}", file=sys.stderr)
    print("pending=" + json.dumps(pending))


if __name__ == "__main__":
    main()
