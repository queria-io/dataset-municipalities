"""A source marked keep_published carries its published rows forward."""

from datetime import date

import duckdb
import pytest

from scripts import build_city

URL = "https://example.org/parcels.zip"
ITEM = {"id": "chiban", "kind": "parcel_map", "table": "parcel_numbers",
        "columns": [{"name": name} for name in ("全国地方公共団体コード", "町字", "地番", "形状")],
        "sources": [{"lg_code": "014249", "url": URL, "format": "ZIP", "page_url": "https://example.org/",
                     "license": "CC BY 4.0", "keep_published": True}]}


@pytest.fixture
def publish(tmp_path, monkeypatch):
    work, data = tmp_path / "work.sqlite", f"{tmp_path}/data/"
    monkeypatch.setenv("FDL_WORKING", str(work))
    monkeypatch.setenv("FDL_DATA_PATH", data)

    def write(url):
        with duckdb.connect() as con:
            con.execute("INSTALL ducklake; LOAD ducklake; INSTALL sqlite; LOAD sqlite")
            con.execute(f"ATTACH 'ducklake:{work}' AS lake (DATA_PATH '{data}', META_TYPE 'sqlite')")
            con.execute("CREATE SCHEMA lake.ods")
            con.execute(f"""CREATE TABLE lake.ods.parcel_numbers AS SELECT '014249' AS "全国地方公共団体コード",
                '字北' AS "町字", '1-2' AS "地番", 'POLYGON ((0 0, 1 0, 1 1, 0 0))' AS "形状",
                '{url}' AS source_url, ['chiban_format'] AS corrections""")
    return write


def test_keeps_the_published_rows_without_a_download(publish, monkeypatch):
    publish(URL)
    monkeypatch.setattr(build_city.read, "download", lambda *_: pytest.fail("downloaded"))
    source, result = build_city.judge_item({"lg_code": "014249"}, ITEM, date(2026, 12, 26))
    assert source.url == URL
    assert result.rows == [{"全国地方公共団体コード": "014249", "町字": "字北", "地番": "1-2",
                            "形状": "POLYGON ((0 0, 1 0, 1 1, 0 0))",
                            "_source_url": URL, "_fixes": ["chiban_format"]}]


def test_fails_without_published_rows_from_the_source(publish):
    publish("https://example.org/other.zip")
    with pytest.raises(ValueError, match="No published chiban rows"):
        build_city.judge_item({"lg_code": "014249"}, ITEM, date(2026, 12, 26))
