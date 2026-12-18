from pathlib import Path

import pyrage
import pytest
import yaml

from scripts import verify_city as verify


def test_verification_cannot_publish():
    source = Path(".github/workflows/verify-city.yml").read_text()
    workflow = yaml.safe_load(source)
    assert workflow["permissions"] == {"contents": "read", "actions": "read"}
    assert list(workflow["jobs"]) == ["verify"]
    assert "permissions" not in workflow["jobs"]["verify"]
    for value in ["secrets.", "build-fdl", "--publish", "pull_request_target", "MUNICIPAL_AGE_RECIPIENT"]:
        assert value not in source
    steps = workflow["jobs"]["verify"]["steps"]
    upload, = [step for step in steps if "upload-artifact" in step.get("uses", "")]
    assert upload["with"]["path"] == "${{ runner.temp }}/city.age"
    assert upload["with"]["retention-days"] == 1
    assert steps[-1]["if"] == "always()"
    assert all("receive" in s["run"] for s in steps if "GH_TOKEN" in s.get("env", {}))


def test_ephemeral_key_and_download(tmp_path, monkeypatch):
    directory = tmp_path / "rehearsal"
    verify.keypair(directory)
    secret = directory / "identity"
    assert secret.stat().st_mode & 0o077 == 0
    key = pyrage.x25519.Identity.from_str(secret.read_text())
    assert str(key.to_public()) == (directory / "recipient").read_text()
    source = tmp_path / "city.age"
    source.write_bytes(b"original")

    def wrong_artifact(entry, folder):
        assert not source.exists()
        assert entry == {"id": 42, "digest": "sha256:hash"}
        (folder / "city.age").write_bytes(b"other")

    monkeypatch.setattr(verify.reuse_city, "download", wrong_artifact)
    with pytest.raises(ValueError, match="ciphertext differs"):
        verify.receive(directory, 42, "hash")


def test_refuse_credentials_and_nonlocal_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "example")
    with pytest.raises(ValueError, match="unprivileged"):
        verify.verify(tmp_path, "abc", 42)
    monkeypatch.setattr(verify.subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(verify.subprocess, "check_output", lambda args: '{"data_path":"https://example.org"}')
    with pytest.raises(ValueError, match="isolated"):
        verify.clone(tmp_path / "work.sqlite")


@pytest.mark.parametrize("hook", ["collect", "copy_notices", "judge_item"])
def test_retrieval_during_build_fails(hook, tmp_path, monkeypatch):
    for name in ("ACTIONS_ID_TOKEN_REQUEST_URL", "GH_TOKEN", "GITHUB_TOKEN", "FDL_REMOTE", "FDL_TOKEN",
                 "QUERIA_TOKEN", "QUERIA_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    verify.keypair(tmp_path / "rehearsal")
    monkeypatch.setattr(verify.city_bundle, "restore", lambda *args: {})
    monkeypatch.setattr(verify, "clone", lambda work: work.parent / "data")
    monkeypatch.setattr(verify.city_bundle, "build", lambda *args: getattr(verify.build_city, hook)())
    with pytest.raises(RuntimeError, match="source fetch forbidden"):
        verify.verify(tmp_path / "rehearsal", "abc", 42)
    assert not (tmp_path / "rehearsal/identity").exists()
