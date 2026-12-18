from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import reuse_city as reuse

PATH = "cities/bibai"


@pytest.fixture
def origin(monkeypatch):
    repo = {"full_name": reuse.REPO}
    source = dict(id=21, repository=repo, head_repository=repo, head_branch="main", head_sha="abc",
                  path=".github/workflows/sync.yml", event="push", run_attempt=1,
                  status="completed", conclusion="failure")
    job = dict(id=1, name="Prepare " + PATH, run_id=21, run_attempt=1, head_sha="abc", conclusion="success",
               steps=[dict(name=name, conclusion="success")
                      for name in ["Verify municipal sources", "Store encrypted inputs"]])
    entry = dict(id=2, name="prepared-bibai", expired=False, workflow_run={"id": 21})
    responses = {
        "git/ref/heads/main": {"object": {"sha": "abc"}},
        "actions/runs/21": source,
        "actions/runs/21/attempts/1/jobs?per_page=100&page=1": {"total_count": 1, "jobs": [job]},
        "actions/runs/21/artifacts?name=prepared-bibai": {"total_count": 1, "artifacts": [entry]},
    }
    monkeypatch.setattr(reuse, "api", responses.__getitem__)
    return source, job, entry


@pytest.mark.parametrize("index,values", [
    (0, {"event": "pull_request"}), (0, {"run_attempt": 2}), (0, {"head_sha": "other"}),
    (0, {"path": "another.yml"}), (0, {"head_repository": {"full_name": "fork"}}),
    (1, {"conclusion": "failure"}), (1, {"steps": []}), (1, {"name": "Prepare cities/other"}),
    (2, {"expired": True}), (2, {"workflow_run": {"id": 2}}),
])
def test_reject_untrusted_origin(origin, index, values):
    assert reuse.artifact(PATH, 21, "abc") == origin[2]
    origin[index].update(values)
    with pytest.raises(ValueError):
        reuse.artifact(PATH, 21, "abc")


def test_check_digest_before_reading(origin, monkeypatch, tmp_path):
    def download(*args, stdout, **kwargs):
        with ZipFile(stdout, "w") as f:
            f.writestr("city.age", b"wrong")

    monkeypatch.setattr(reuse.subprocess, "run", download)
    with pytest.raises(ValueError, match="digest"):
        reuse.download({"id": 11, "digest": "sha256:wrong"}, tmp_path)
    assert not (tmp_path / "city.age").exists()


def test_only_publish_explicitly(origin, monkeypatch, tmp_path):
    for name in ("GITHUB_ACTIONS", "FDL_REMOTE", "FDL_PUSH_VERSION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(reuse, "ROOT", tmp_path)
    key = tmp_path / "identity"
    key.write_text("# test\nAGE-SECRET-KEY-TEST")
    monkeypatch.setattr(reuse.subprocess, "check_output", lambda cmd, **kw: "abc" if "rev-parse" in cmd else b"")
    monkeypatch.setattr(reuse, "download", lambda *args: None)
    monkeypatch.setattr(reuse.city_bundle, "restore", lambda *args: {"rows": 1})
    calls = []
    monkeypatch.setattr(reuse.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)))
    reuse.reuse(PATH, 21, key)
    assert not calls
    reuse.reuse(PATH, 21, key, publish=True)
    (cmd, kwargs), = calls
    assert kwargs["cwd"] == tmp_path / PATH and kwargs["check"]
    assert cmd[:3] == [str(tmp_path / "shared/scripts/build-fdl.sh"), "python", str(tmp_path / "scripts/city_bundle.py")]
    assert not Path(cmd[3]).exists()
