import sys
from pathlib import Path

import pytest

from scripts import build_city, build_theme, prepare_city


@pytest.mark.parametrize("path", [
    "cities/tsukuba", "cities/tokyo_nakano", "prefectures/pref_tokyo", "cities/../cities/abashiri",
    "themes/aed", "cities/unknown_city", "coverage", "/tmp/", "cities/abashiri/extra",
])
def test_only_standard_hosted_targets(path):
    assert not prepare_city.eligible(path)


def test_local_excluded():
    name = next(iter(prepare_city.groups.local_cities()))
    assert not prepare_city.eligible("cities/" + name)


@pytest.fixture
def city(monkeypatch):
    item = {"id": "aed", "columns": [{"name": "name"}]}
    source = build_city.catalog.Source("AED", "aed.csv", "https://example.org/aed", "CSV", "", "", "CC0")
    result = build_city.judge.Result([], ["name"], [{"name": "example", "_fixes": []}])
    monkeypatch.setattr(prepare_city, "previous_sources", lambda dataset: ("version", {"aed"}))
    monkeypatch.setattr(build_city, "load_items", lambda: [item])
    monkeypatch.setattr(build_city, "judge_item", lambda *args: (source, result))
    monkeypatch.setattr(build_city, "municipality", lambda dataset: {"lg_code": "012114"})

    def unexpected(*args, **kwargs):
        pytest.fail("unexpected build or notification")

    for hook in ("main", "copy_notices", "report_sources", "dbtRunner"):
        monkeypatch.setattr(build_city, hook, unexpected)
    return result


def test_prepare_and_discard(city, monkeypatch):
    directories = []

    def check_parent(dataset, version):
        assert dataset == "abashiri" and version == "version"
        directories.append(Path.cwd())
        assert Path("build/ods_aed.parquet").is_file()

    monkeypatch.setattr(build_theme, "public_source", check_parent)
    initial = Path.cwd()
    summary = prepare_city.prepare("cities/abashiri")
    assert summary["rows"] == 1 and summary["parent"] == "version"
    assert len(summary["sha256"]) == 64
    assert Path.cwd() == initial and not directories[0].exists()


def test_reject_moved_parent(city, monkeypatch):
    def moved(*args):
        raise ValueError("main moved")

    monkeypatch.setattr(build_theme, "public_source", moved)
    with pytest.raises(ValueError, match="main moved"):
        prepare_city.prepare("cities/abashiri")


def test_partial_or_missing_sources(city, monkeypatch):
    city.issues.append(build_city.judge.Issue("unreachable"))
    with pytest.raises(ValueError, match="incomplete"):
        prepare_city.prepare("cities/abashiri")
    city.issues.clear()
    monkeypatch.setattr(prepare_city, "previous_sources", lambda dataset: ("version", {"aed", "missing"}))
    with pytest.raises(ValueError, match="incomplete"):
        prepare_city.prepare("cities/abashiri")
    city.rows.clear()
    with pytest.raises(ValueError, match="incomplete"):
        prepare_city.prepare("cities/abashiri")


def test_failure_does_not_log_source_details(monkeypatch, capsys):
    def fail(path):
        print("sensitive")
        raise ValueError("sensitive")

    monkeypatch.delenv("CITY_RECIPIENT", raising=False)
    monkeypatch.setattr(sys, "argv", ["prepare_city.py", "cities/abashiri"])
    monkeypatch.setattr(prepare_city, "prepare", fail)
    monkeypatch.setattr(prepare_city.logging, "disable", lambda level: None)
    assert prepare_city.main() == 1
    out, err = capsys.readouterr()
    assert not out and "ValueError" in err and "sensitive" not in err


@pytest.fixture
def encrypted(city, tmp_path, monkeypatch):
    from scripts import city_bundle as bundle
    import pyrage

    key = pyrage.x25519.Identity.generate()
    monkeypatch.setenv("GITHUB_SHA", "abc")
    monkeypatch.setenv("GITHUB_RUN_ID", "23")
    monkeypatch.setenv("CITY_RECIPIENT", str(key.to_public()))
    monkeypatch.setattr(bundle, "apply_head", lambda _: "apply1")
    monkeypatch.setattr(build_theme, "public_source", lambda dataset, version: ("version", "", ""))

    def notices(code, *, required):
        assert required
        build_city.write_parquet("notices_notice", ["lg_code"], [[code]])

    monkeypatch.setattr(build_city, "copy_notices", notices)
    prepare_city.prepare("cities/abashiri", tmp_path / "city.age")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["city.age"]
    assert b"example.org" not in (tmp_path / "city.age").read_bytes()
    return str(key)


def test_build_saved_inputs_without_fetch(encrypted, tmp_path, monkeypatch):
    from scripts import city_bundle as bundle
    import json

    info = bundle.restore(tmp_path, encrypted, "cities/abashiri", "abc", 23)
    assert info["rows"] == 1 and len(info["files"]) == 8
    assert info["files"]["notices_notice.parquet"]["rows"] == 1
    assert info["files"]["checks_source.parquet"]["rows"] == 1
    target = tmp_path / "cities/abashiri"
    target.mkdir(parents=True)
    monkeypatch.chdir(target)
    monkeypatch.setattr(bundle, "ROOT", tmp_path)
    monkeypatch.setenv("FDL_WORKING", "work.sqlite")
    status = dict(base="other", ref="refs/heads/apply", remote=build_theme.PUBLIC_DATASETS + "/abashiri/")
    monkeypatch.setattr(bundle.subprocess, "check_output", lambda *args: json.dumps(status))
    for hook in ("collect", "copy_notices", "judge_item"):
        monkeypatch.setattr(build_city, hook, lambda *_: pytest.fail("unexpected fetch"))
    calls = []
    monkeypatch.setattr(build_city, "build_models", lambda: calls.append(Path("build/ods_aed.parquet").read_bytes()))
    with pytest.raises(ValueError, match="working catalog"):
        bundle.build(tmp_path, "abc", 23)
    assert not calls
    status["base"] = "apply1"
    bundle.build(tmp_path, "abc", 23)
    assert calls == [(tmp_path / "ods_aed.parquet").read_bytes()]
    assert not Path("build").is_symlink()


def test_reject_stale_or_incomplete(encrypted, tmp_path, monkeypatch):
    from scripts import city_bundle as bundle

    args = (tmp_path, "cities/abashiri", "abc", 23)
    info = bundle.restore(tmp_path, encrypted, *args[1:])
    for wrong in [("cities/bibai", "abc", 23), ("cities/abashiri", "def", 23), ("cities/abashiri", "abc", 24)]:
        with pytest.raises(ValueError, match="revision"):
            bundle.validate(tmp_path, *wrong)
    with monkeypatch.context() as patch:
        patch.setattr(bundle, "time", lambda: info["started"] + 86400)
        with pytest.raises(ValueError, match="time"):
            bundle.validate(*args)
    with monkeypatch.context() as patch:
        patch.setattr(bundle, "apply_head", lambda _: "other")
        with pytest.raises(ValueError, match="apply moved"):
            bundle.validate(*args)
    (tmp_path / "checks_source.parquet").write_bytes((tmp_path / "notices_notice.parquet").read_bytes())
    with pytest.raises(ValueError, match="table mismatch"):
        bundle.validate(*args)
    (tmp_path / "checks_coverage.parquet").unlink()
    with pytest.raises(ValueError, match="missing table"):
        bundle.validate(*args)


def test_corrupt_ciphertext(encrypted, tmp_path):
    from scripts import city_bundle as bundle
    import pyrage

    file = tmp_path / "city.age"
    file.write_bytes(file.read_bytes()[:-1])
    with pytest.raises((OSError, pyrage.DecryptError), match="decrypt"):
        bundle.restore(tmp_path, encrypted, "cities/abashiri", "abc", 23)
