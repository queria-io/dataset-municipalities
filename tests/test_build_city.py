from dataclasses import replace
from types import SimpleNamespace

import duckdb
import pytest

from municipalities import catalog
from scripts import build_city

CHIBAN = {"keywords": ["地番"], "sources": [{"lg_code": "131016", "page_url": "https://example.jp/split"}]}


def package(id, page_url, modified):
    return catalog.Package(id, "地番参考図", modified, page_url, "CC BY 4.0",
                           [catalog.Resource(id, f"https://example.jp/{id}.csv", "CSV", modified)])


def test_a_prefecture_searches_each_bureau_and_leaves_files_split_by_municipality(monkeypatch):
    found = [replace(package("split", "https://example.jp/split", "2026-02-01"), organization="t000005"),
             replace(package("own", "https://example.jp/own", "2026-01-01"), organization="t000008"),
             replace(package("other", "https://example.jp/other", "2026-03-01"), organization="t131016")]
    monkeypatch.setattr(build_city.catalog, "packages", lambda portal, org, item: found)
    tokyo = {"lg_code": "130001", "portal": "https://catalog.example.jp", "portal_organization": "t000005|t000008"}
    assert build_city.find(tokyo, CHIBAN).resource_name == "own"


def test_a_municipality_takes_any_file_of_its_organization(monkeypatch):
    monkeypatch.setattr(build_city.catalog, "packages",
                        lambda portal, org, item: [package("split", "https://example.jp/split", "2026-02-01")])
    chiyoda = {"lg_code": "131016", "portal": "https://catalog.example.jp", "portal_organization": "t131016"}
    assert build_city.find(chiyoda, CHIBAN).resource_name == "split"


def test_a_municipality_takes_the_files_of_its_departments_on_dataeye(monkeypatch):
    aed = replace(package("own", "https://hiroshima-opendata.dataeye.jp/datasets/1", "2026-02-01"),
                  organization="150", organization_name="三原市保健福祉部")
    monkeypatch.setattr(build_city.catalog, "packages", lambda portal, org, item: [aed])
    mihara = {"lg_code": "342041", "portal": "https://hiroshima-opendata.dataeye.jp", "portal_organization": "81"}
    assert build_city.find(mihara, CHIBAN).resource_name == "own"
    # A search that is not limited to the organization keeps only its own files.
    assert build_city.find(mihara | {"portal": "https://catalog.example.jp"}, CHIBAN) is None


AED = {"id": "aed", "keywords": ["AED"], "excludes": [], "columns": [{"name": "名称"}]}
LABELS = {"document_only": {"requirement": "項目の統一"}, "not_vector": {"requirement": "項目の統一"}}


def test_a_document_is_recorded_without_reading_it(monkeypatch):
    pdf = catalog.Package("1", "AED", "2026-01-01", "https://example.jp/aed", "",
                          [catalog.Resource("aed", "https://example.jp/aed.pdf", "PDF", "2026-01-01")])
    monkeypatch.setattr(build_city.catalog, "packages", lambda portal, org, item: [pdf])
    monkeypatch.setattr(build_city.read, "download", lambda *a: (_ for _ in ()).throw(AssertionError("downloaded")))
    city = {"lg_code": "252018", "portal": "https://catalog.example.jp", "portal_organization": "o"}
    source, result = build_city.judge_item(city, AED, None)
    assert [(i.label, i.original) for i in result.issues] == [("document_only", "PDF")]
    assert build_city.stage(source, result.issues, LABELS) == 0


def test_a_parcel_map_in_pdf_keeps_its_stage():
    source = catalog.Source("地番図", "地番図", "https://example.jp/a.pdf", "PDF", "", "https://example.jp", "")
    issues = [build_city.judge.Issue("not_vector", original="PDF")]
    assert build_city.stage(source, issues, LABELS) == 1


def test_the_first_rows_of_a_table_file_are_kept_as_they_were_read(tmp_path, monkeypatch):
    import duckdb

    monkeypatch.setattr(build_city, "BUILD", tmp_path)
    rows = [["AED設置箇所一覧", ""], ["名称", "緯度"]] + [[f"施設{i}", "35.1"] for i in range(60)]
    # A GeoJSON file's rows are a table built from it, not the file's own rows
    files = {"aed": build_city.ReadFile("CSV", b"", rows),
             "toilet": build_city.ReadFile("GEOJSON", b"", rows)}
    build_city.write_original_rows("131016", {"aed": "https://example.com/aed.csv", "toilet": "https://example.com/t.geojson"}, files)
    kept = duckdb.connect().execute(
        f"SELECT row_number, cells FROM '{tmp_path}/checks_original_rows.parquet' ORDER BY cast(row_number AS int)"
    ).fetchall()
    assert len(kept) == build_city.ORIGINAL_ROWS
    assert kept[0] == ("1", ["AED設置箇所一覧", ""])
    assert kept[1] == ("2", ["名称", "緯度"])



def test_evacuations_address_alias_only_applies_to_its_configured_source(monkeypatch):
    from datetime import date

    item = {
        "id": "evacuation_space",
        "row_name": "名称",
        "columns": [
            {"name": "名称", "requirement": "必須", "format": "文字列"},
            {"name": "所在地_連結表記", "requirement": "必須", "format": "文字列"},
        ],
        "identifiers": [],
        "sources": [
            {
                "lg_code": "432164",
                "title": "指定緊急避難場所一覧",
                "url": "https://example.jp/koshi.csv",
                "page_url": "https://example.jp/koshi",
                "format": "CSV",
                "license": "CC BY 4.0",
                "aliases": {"所在地_連結標記": "所在地_連結表記"},
            },
            {
                "lg_code": "433683",
                "title": "指定緊急避難場所一覧",
                "url": "https://example.jp/nagasu.csv",
                "page_url": "https://example.jp/nagasu",
                "format": "CSV",
                "license": "CC BY 4.0",
            },
        ],
    }
    original = "名称,所在地_連結標記\n公園,市内1番地\n".encode()
    monkeypatch.setattr(build_city.read, "download", lambda url, format: original)
    today = date(2026, 12, 14)

    _, configured = build_city.judge_item({"lg_code": "432164"}, item, today)
    _, other = build_city.judge_item({"lg_code": "433683"}, item, today)
    assert [row["所在地_連結表記"] for row in configured.rows] == ["市内1番地"]
    assert not other.rows



def test_configured_spreadsheet_can_select_data_sheet(monkeypatch):
    from datetime import date
    from io import BytesIO

    from openpyxl import Workbook

    workbook = Workbook()
    workbook.active.append(["Example sheet"])
    data_sheet = workbook.create_sheet("Results")
    data_sheet.append(["名称"])
    data_sheet.append(["市民会館"])
    output = BytesIO()
    workbook.save(output)
    monkeypatch.setattr(build_city.read, "download", lambda *_: output.getvalue())
    item = {
        "id": "fixture",
        "columns": [{"name": "名称", "requirement": "必須", "format": "文字列"}],
        "row_name": "名称",
        "identifiers": [],
        "sources": [{
            "lg_code": "252018",
            "title": "公開データ",
            "page_url": "https://example.jp/",
            "url": "https://example.jp/results.xlsx",
            "format": "XLSX",
            "sheet": "Results",
        }],
    }
    _, result = build_city.judge_item({"lg_code": "252018"}, item, date(2026, 12, 15))
    assert [row["名称"] for row in result.rows] == ["市民会館"]


def test_source_state_accounts_for_missing_files_and_unknown_history():
    result = build_city.judge.Result([], [], [{"名称": "AED"}])
    found = (AED, object(), result)
    missing = ({"id": "other"}, None, None)
    assert build_city.source_state([found, missing], {"aed"}) == "checked"
    assert build_city.source_state([found, missing], {"aed", "other"}) == "partial"
    assert build_city.source_state([found], None) == "partial"
    assert build_city.source_state([missing], set()) is None
    assert build_city.source_state([missing], {"other"}) == "partial"
    assert build_city.source_state([(AED, object(), None)], {"aed"}) == "partial"
    assert build_city.source_state([(AED, object(), replace(result, rows=[]))], {"aed"}) == "partial"


def test_a_city_that_had_files_is_not_built_empty():
    missing = (AED, None, None)
    with pytest.raises(SystemExit, match="fussa: no file found"):
        build_city.require_sources("fussa", [missing], {"aed"})
    build_city.require_sources("fussa", [missing, ({"id": "other"}, object(), None)], {"aed"})
    build_city.require_sources("fussa", [missing], set())
    build_city.require_sources("fussa", [missing], None)


def test_a_file_known_to_be_another_publishers_does_not_keep_the_last_build(monkeypatch):
    rejected = {("394246", "aed"): {"https://example.jp/other.csv": 0}}
    monkeypatch.setattr(build_city.rejected_sources, "rejected", lambda: rejected)
    with duckdb.connect() as con:
        con.execute("""
            ATTACH ':memory:' AS previous;
            CREATE SCHEMA previous.checks;
            CREATE TABLE previous.checks.source AS
                SELECT * FROM (VALUES ('aed', 'https://example.jp/other.csv'),
                                      ('tourism', 'https://example.jp/own.csv')) AS t(item, url);
            CREATE TABLE previous.checks.coverage AS SELECT item, 57 AS "rows" FROM previous.checks.source;
        """)
        checks = {item: SimpleNamespace(code="394246") for item in ("aed", "tourism")}
        assert build_city.previous_sources(con, checks) == {"tourism"}
        assert build_city.previous_sources(con, {}) == {"aed", "tourism"}


def test_skips_are_not_checks_and_unreachable_is_partial():
    result = build_city.judge.Result([], [], [{"名称": "AED"}])
    found = (AED, object(), result)
    for label in ("document_only", "license_restricted", "not_vector", "license_unknown", "unreachable"):
        issue = build_city.judge.Issue(label)
        unread = ({"id": "other"}, object(), replace(result, issues=[issue], rows=[]))
        assert build_city.source_state([found, unread], {"aed"}) == "partial"
        assert build_city.source_state([unread], set()) == ("partial" if label == "unreachable" else None)


def test_report_is_optional_and_uses_the_dataset_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(build_city, "ROOT", tmp_path)
    city = tmp_path / "cities/example"
    city.mkdir(parents=True)
    monkeypatch.chdir(city)
    helper = tmp_path / "dataset_event.py"
    calls = []

    def run(command, *, check, timeout):
        calls.append(command)
        assert check and timeout == 6
        raise build_city.subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(build_city.subprocess, "run", run)
    build_city.report_sources(helper, None)
    build_city.report_sources(helper, "partial")
    assert calls == [["python3", str(helper), "partial", "cities/example"]]


def test_csv_member_is_used_for_rows_preview_and_scoring(monkeypatch):
    import io
    import zipfile
    from datetime import date

    data = "名称\n公園\n".encode()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("folder/places.csv", data)
        z.writestr("other.csv", "名称\n学校\n")
    monkeypatch.setattr(build_city.read, "download", lambda *args: archive.getvalue())
    entry = {"lg_code": "432164", "title": "指定緊急避難場所一覧", "format": "CSV",
             "license": "CC BY 4.0", "url": "https://example.jp/data.zip",
             "page_url": "https://example.jp/data", "archive_member": "places.csv"}
    item = {"id": "evacuation_space", "row_name": "名称", "identifiers": [], "sources": [entry],
            "columns": [{"name": "名称", "requirement": "必須", "format": "文字列"}]}
    files = {}
    _, result = build_city.judge_item({"lg_code": "432164"}, item, date(2026, 12, 29), files)
    assert [row["名称"] for row in result.rows] == ["公園"]
    assert files["evacuation_space"].data == data
    entry["archive_member"] = "missing.csv"
    with pytest.raises(ValueError, match="Expected one ZIP member"):
        build_city.judge_item({"lg_code": "432164"}, item, date(2026, 12, 29))
