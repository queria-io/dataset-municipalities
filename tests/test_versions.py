import json

import pytest

from municipalities import versions

FIRST, SECOND = (f"01a2a013-1d86-7b8e-acda-c2c2377d723{i}" for i in "ab")


@pytest.fixture
def published(monkeypatch):
    root = f"{versions.PUBLIC_DATASETS}/uji"
    files = {f"{root}/datapackage.json": {"resources": [
        {"name": "1.0.0", "fdl:commit": FIRST}, {"name": "1.1.0", "fdl:commit": SECOND}]}}
    for commit, parent in ((FIRST, {}), (SECOND, {"fdl:parent": FIRST})):
        files[f"{root}/commits/{commit}.json"] = parent | {
            "fdl:ducklakeCatalog": {"path": f"commits/{commit}.db", "dataPath": f"{root}/tables/"}}
    monkeypatch.setattr(versions, "read", files.__getitem__)
    return root


def test_latest_and_earlier_version(published):
    latest = versions.version("uji")
    assert latest == (SECOND, FIRST, f"{published}/commits/{SECOND}.db", f"{published}/tables/")
    assert versions.version("uji", latest.parent).parent is None
    with pytest.raises(ValueError, match="not a version ID"):
        versions.version("uji", "../other")


def test_version_the_build_started_from(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert versions.building() is None
    (tmp_path / ".fdl").mkdir()
    for content, expected in (("{}", None), ('{"fdl:commit": "x"}', None), (json.dumps({"fdl:commit": FIRST}), FIRST)):
        (tmp_path / ".fdl/parent.json").write_text(content)
        assert versions.building() == expected


def test_native_manifest_and_default_data_path(monkeypatch):
    root = f"{versions.PUBLIC_DATASETS}/uji"
    files = {
        f"{root}/datapackage.json": {"resources": [{"fdl:commit": SECOND, "path": f"datapackage-{SECOND}.json"}]},
        f"{root}/datapackage-{SECOND}.json": {
            "fdl:commit": SECOND, "fdl:parent": FIRST, "fdl:ducklakeCatalog": {"path": f"commits/{SECOND}.db"}
        },
    }
    monkeypatch.setattr(versions, "read", files.__getitem__)
    assert versions.version("uji") == (SECOND, FIRST, f"{root}/commits/{SECOND}.db", f"{root}/tables/")
