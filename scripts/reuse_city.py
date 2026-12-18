"""Verify a single recovery artifact. Publishing requires an explicit local invocation."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import city_bundle, prepare_city, resume_cities  # noqa: E402

REPO = "queria-io/dataset-municipalities"


def api(path: str):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/{path}"], timeout=30))


def artifact(path: str, run: int, sha: str) -> dict:
    if not prepare_city.eligible(path) or run < 1:
        raise ValueError("invalid target")
    if api("git/ref/heads/main")["object"]["sha"] != sha:
        raise ValueError("checkout must match main")
    source = api(f"actions/runs/{run}")
    if (source["id"] != run or source["repository"]["full_name"] != REPO
            or source["head_repository"]["full_name"] != REPO or source["head_branch"] != "main"
            or source["head_sha"] != sha or source["path"] != ".github/workflows/sync.yml"
            or source["event"] not in ("schedule", "push") or source["run_attempt"] != 1
            or source["status"] != "completed" or source["conclusion"] not in ("success", "failure")):
        raise ValueError("untrusted preparation run")
    # The original Apply may have failed. Only the exact preparation job must have succeeded.
    matches = [job for job in resume_cities.jobs(run, api) if job["name"] == f"Prepare {path}"]
    if len(matches) != 1:
        raise ValueError("ambiguous preparation")
    job = matches[0]
    steps = [s["name"] for s in job["steps"] if s["conclusion"] == "success"]
    if ((job["run_id"], job["run_attempt"], job["head_sha"], job["conclusion"]) != (run, 1, sha, "success")
            or "Verify municipal sources" not in steps or "Store encrypted inputs" not in steps):
        raise ValueError("preparation incomplete")
    name = "prepared-" + Path(path).name
    response = api(f"actions/runs/{run}/artifacts?name={name}")
    if response["total_count"] != 1 or len(response["artifacts"]) != 1:
        raise ValueError("missing or ambiguous artifact")
    entry = response["artifacts"][0]
    if entry["name"] != name or entry["expired"] or entry["workflow_run"]["id"] != run:
        raise ValueError("wrong or expired artifact")
    return entry


def download(entry: dict, directory: Path) -> None:
    archive = directory / "artifact.zip"
    with archive.open("xb") as stream:
        subprocess.run(["gh", "api", f"repos/{REPO}/actions/artifacts/{int(entry['id'])}/zip"],
                       stdout=stream, check=True, timeout=300)
    if entry["digest"] != "sha256:" + city_bundle.sha256(archive):
        raise ValueError("artifact digest mismatch")
    with ZipFile(archive) as outer:
        if outer.namelist() != ["city.age"]:
            raise ValueError("unexpected artifact contents")
        with outer.open("city.age") as source, (directory / "city.age").open("xb") as target:
            shutil.copyfileobj(source, target)


def reuse(path: str, run: int, key: Path, publish: bool = False) -> None:
    if os.environ.get("GITHUB_ACTIONS") or os.environ.get("FDL_PUSH_VERSION") or os.environ.get("FDL_REMOTE"):
        raise ValueError("use a local checkout with the default remote")
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise ValueError("use a clean checkout")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    entry = artifact(path, run, sha)
    with TemporaryDirectory() as scratch:
        directory = Path(scratch).resolve()
        download(entry, directory)
        identity, = [line.strip() for line in key.read_text().splitlines() if line.startswith("AGE-SECRET-KEY-")]
        info = city_bundle.restore(directory, identity, path, sha, run)
        print(json.dumps({k: v for k, v in info.items() if k != "files"}), flush=True)
        if publish:
            target = ROOT / path
            if any(os.path.lexists(target / name) for name in ("build", ".fdl")):
                raise ValueError("use a fresh checkout without build or .fdl")
            if api("git/ref/heads/main")["object"]["sha"] != sha:
                raise ValueError("main moved")
            subprocess.run([str(ROOT / "shared/scripts/build-fdl.sh"), "python",
                            str(ROOT / "scripts/city_bundle.py"), str(directory), sha, str(run)],
                           cwd=target, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("run", type=int)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--publish", action="store_true", help="build and publish the validated snapshot")
    args = parser.parse_args()
    reuse(args.path, args.run, args.identity, args.publish)
