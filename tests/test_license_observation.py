import json
import urllib.error
from datetime import date
from types import SimpleNamespace

import pytest

from municipalities import catalog, license_observation as licenses, observations, site
from scripts import archive_observations as archive, build_city, observation_report


@pytest.mark.parametrize(("raw", "expected"), [
    ("表示（CC BY）", "CC-BY"), ("http://www.opendefinition.org/licenses/cc-by", "CC-BY"),
    ("cc-by-40-intl", "CC-BY-4.0"), ("cc-by4_0", "CC-BY-4.0"), ("JP-PDL-1.0", "PDL-1.0"),
    ("ＣＣ ＢＹ ２．１ 日本", "CC-BY-2.1-JP"), ("Creative Commons Attribution", "CC-BY"),
    ("CC BY-NC-SA 4.0", "CC-BY-NC-SA-4.0"), ("CC0", "CC0-1.0"),
    ("政府標準利用規約（第2.0版）", "GJSTU-2.0"), ("公共データ利用規約", "PDL"),
    ("https://creativecommons.org/licenses/by/2.1/jp/deed.ja", "CC-BY-2.1-JP"),
    ("https://creativecommons.org/licenses/by/4.0/?q=secret", "other"),
    ("CC BY 4.0 ただし一部を除く", "other"), ("notspecified", "unspecified"), ("　", ""),
])
def test_license_names(raw, expected):
    assert licenses.normalize(raw) == expected
    assert licenses.normalize(expected) == expected


def test_catalog_retains_resource_and_package_evidence(monkeypatch):
    terms = "https://creativecommons.org/licenses/by/4.0/"
    calls = []
    monkeypatch.setattr(site, "license_status", lambda url: calls.append(url) or "404")
    packages = catalog._ckan_packages("https://example.test", [{
        "name": "aed", "id": "id", "title": "AED", "metadata_modified": "2026-12-23",
        "license_id": "cc-by-40-intl", "license_title": "CC BY", "license_url": terms,
        "resources": [{"url": "x", "format": "CSV", "license_title": "CC BY 2.1 JP",
                       "license_url": "https://127.0.0.1/?private"}, {"url": "y", "format": "PDF", "license": "CC0"}],
    }])
    selected = catalog.choose({}, packages)
    assert selected.license == "CC BY 2.1 JP"
    info = licenses.inspect(selected)
    assert info == dict(origin="catalog", license="CC-BY-2.1-JP", link="404",
                        terms=["CC-BY-2.1-JP", "other", "CC-BY-4.0", "CC-BY"])
    assert calls == [terms]
    assert licenses.valid(info)
    assert not licenses.valid(info | {"terms": ["private"]})
    assert catalog.choose({"kind": "parcel_map"}, packages).license == "cc-by-40-intl"


def test_shirasagi_license_and_empty_metadata():
    packages = catalog._shirasagi_packages([dict(id=1, name="x", url="y", resources=[
        {"url": "x", "format": "CSV", "license": {"name": "CC BY 4.0"}}])])
    assert licenses.inspect(catalog.choose({}, packages))["terms"] == ["CC-BY-4.0"]
    empty = catalog._shirasagi_packages([dict(id=1, name="x", url="y", resources=[{"url": "x", "format": "CSV"}])])
    assert licenses.inspect(catalog.choose({}, empty)) == dict(origin="catalog", license="", terms=[], link="unchecked")


@pytest.mark.parametrize(("code", "status"), [(403, "unknown"), (404, "404"), (410, "410"), (500, "unknown")])
def test_license_probe_is_not_a_failed_data_request(code, status, monkeypatch):
    def fail(req, *, timeout, same_origin):
        assert same_origin
        raise urllib.error.HTTPError(req.full_url, code, "hidden", {}, None)

    monkeypatch.setattr(site, "open_url", fail)
    monkeypatch.setattr(site._Host, "allows", lambda self, url: True)
    monkeypatch.setattr(site, "WAIT", 0)
    monkeypatch.setattr(observations, "request_failure", lambda *_: pytest.fail("misclassified failure"))
    site.license_status.cache_clear()
    assert site.license_status(licenses.PDL_URL) == status
    site.license_status.cache_clear()


def test_list_observation_includes_only_file_rows_and_source_columns(monkeypatch, tmp_path):
    monkeypatch.setattr(site, "license_status", lambda url: "410")
    path = tmp_path / "rows"
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("MUNICIPAL_OBSERVATIONS", str(path))
    columns = ["データセット_タイトル", "ファイル_ID", *licenses.COLUMNS.values()]
    source = dict(lg_code="012041", url="https://example.test/x.csv", page_url="https://example.test",
                  format="CSV", license="CC BY 4.0")
    item = dict(id="open_data_list", columns=[dict(name=c, requirement="任意", format="文字列") for c in columns],
                row_name=columns[0], sources=[source], identifiers=[])
    rows = [[columns[0], columns[1], "ファイル_ライセンス", "ファイル_利用規約"],
            ["dataset only"], ["a", "1"], ["b", "2", "CC BY"], ["c", "3", "CC BY", licenses.PDL_URL]]
    monkeypatch.setattr(build_city.read, "download", lambda *_: b"")
    monkeypatch.setattr(build_city.read, "read", lambda *_: SimpleNamespace(rows=rows))
    with observations.observe("012041", item["id"]) as check:
        src, result = build_city.judge_item({"lg_code": "012041"}, item, date(2026, 12, 23))
        check.finish(src, result, searched=True)
    event = json.loads(path.read_text().splitlines()[-1])
    assert archive.valid(event)
    info = event["licensing"]
    assert info["origin"] == "configured"
    assert info["list"] == dict(columns=["license", "terms"], files=3, missing=1, unversioned=1, copyright=0,
                                checked=1, broken=1)
    assert event["operations"]["OP-03"] == 1
    assert not archive.valid(event | {"licensing": info | {"raw": "private"}})
    assert not archive.valid(event | {"item": "aed"})
    assert not archive.valid(event | {"rows": 2})
    assert not archive.valid(event | {"rows": "2"})
    assert not archive.valid(event | {"licensing": info | {"list": info["list"] | {"columns": ["private"]}}})
    assert licenses.summarize([], [{"ファイル_タイトル": "x", "ファイル_著作権表記": "private"}]) == dict(
        files=1, missing=1, unversioned=0, copyright=1)


def test_license_report_orders_checks_and_suppresses_wrong_publishers():
    info = dict(origin="catalog", license="CC-BY", terms=["CC-BY"], link="unchecked")
    first = dict(lg_code="012041", item="aed", check_id="x", at="2026-12-22T12:00:00Z", run_id=1, attempt=1,
                 state="ready", stage="normalize", url_sha256="b" * 64, issues={}, fixed={}, licensing=info)
    second = first | dict(attempt=2, licensing=info | {"license": "", "terms": []})
    state = observation_report.update({}, [second, first, first | {"lg_code": "010006"}])
    row, = observation_report.license_report(state)["rows"]
    assert row == dict(code="012041", item="aed", at="2026-12-22T12:00:00.000000+00:00",
                       url_sha256="b" * 64, **second["licensing"])
    later = observation_report.update(state, [first | dict(attempt=3, state="failed", error="publisher_mismatch")])
    tombstone, = observation_report.license_report(observation_report.update(later, [second]))["rows"]
    assert tombstone["origin"] == "excluded" and not tombstone["terms"]


def test_old_inventory_url_and_bodik_links():
    calls = []
    terms = "https://odcs.bodik.jp/012041/tos/"
    rows = [{"データセット_URL": "a", "ファイル_利用規約": terms},
            {"データセット_URL": "b", "ファイル_利用規約": terms + "?private"},
            {"データセット_URL": "c", "ファイル_ライセンス": "表示（CC BY）"}]
    assert licenses.summarize(["データセット_URL"], rows)["files"] == 0
    summary = licenses.summarize(["URL", *licenses.COLUMNS.values()], rows,
                                 probe=lambda url: calls.append(url) or "ok")
    assert calls == [terms]
    assert summary["files"] == 3 and summary["checked"] == 1 and summary["unversioned"] == 1


def test_legacy_list_maps_license_and_terms_before_checking(monkeypatch, tmp_path):
    path = tmp_path / "rows"
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("MUNICIPAL_OBSERVATIONS", str(path))
    item = next(i for i in build_city.load_items() if i["id"] == "open_data_list")
    rows = [["NO", "市区町村コード", "市区町村名", "データ名称", "最終更新日", "URL", "ライセンス", "利用規約", "著作権表記"],
            ["1", "012041", "旭川市", "a", "2026-12-23", "a.csv", "表示（CC BY）", "", "private"],
            ["2", "012041", "旭川市", "b", "2026-12-23", "b.csv", "", "規約はサイト参照", ""]]
    item["sources"] = [dict(lg_code="012041", url="https://example.test/x.csv", page_url="x", format="CSV")]
    monkeypatch.setattr(build_city.read, "download", lambda *_: b"")
    monkeypatch.setattr(build_city.read, "read", lambda *_: SimpleNamespace(rows=rows))
    with observations.observe("012041", item["id"]) as check:
        src, result = build_city.judge_item({"lg_code": "012041"}, item, date(2026, 12, 23))
        check.finish(src, result, searched=True, item=item)
    event = json.loads(path.read_text().splitlines()[-1])
    assert archive.valid(event)
    assert event["licensing"]["list"] == dict(columns=["license", "terms", "copyright"], files=2,
                                               missing=0, unversioned=1, copyright=1, checked=0, broken=0)
    assert event["operations"]["OP-03"] == 0 and "private" not in path.read_text()
