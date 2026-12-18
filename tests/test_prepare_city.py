import sys
from pathlib import Path
from types import SimpleNamespace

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
    source = SimpleNamespace(url="https://example.org/aed")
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

    monkeypatch.setattr(sys, "argv", ["prepare_city.py", "cities/abashiri"])
    monkeypatch.setattr(prepare_city, "prepare", fail)
    monkeypatch.setattr(prepare_city.logging, "disable", lambda level: None)
    assert prepare_city.main() == 1
    out, err = capsys.readouterr()
    assert not out and "ValueError" in err and "sensitive" not in err
