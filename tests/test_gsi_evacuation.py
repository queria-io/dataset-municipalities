import csv
from datetime import date

import duckdb
import pytest
import yaml

from municipalities import gsi_evacuation, read
from scripts import build_city, generate


CSV = "https://hinanmap.gsi.go.jp/hinanjocp/defaultFtpData/csv/01517_2.csv"


def test_gsi_sources_keep_an_explicit_source_and_publish_gsi_attribution(tmp_path):
    sources = [{"lg_code": "015172", "url": "https://example.jp/direct.csv"}]
    (tmp_path / "01.csv").write_text(
        f"lg_code,url,modified\n015172,{CSV},2026-01-01\n"
        f"015181,{CSV.replace('01517', '01518')},2026-01-01\n"
    )
    item = gsi_evacuation.with_sources({"sources": sources}, tmp_path)
    assert item["sources"][0] == sources[0]
    assert item["sources"][1]["lg_code"] == "015181"
    assert item["sources"][1]["page_url"] in item["source_attributions"]
    assert item["licenses"] == ["CC-BY-4.0", gsi_evacuation.LICENSE_DEFINITION]


def test_gsi_download_rejects_a_csv_for_another_municipality(monkeypatch):
    data = "共通ID,施設・場所名\nE0151800000001,公民館\n".encode()
    monkeypatch.setattr(read.site, "get_bytes", lambda url, *, same_origin: data)
    with pytest.raises(ValueError, match="municipality 01517"):
        read.download(CSV, "CSV")
    assert read.download(CSV.replace("01517", "01518"), "CSV") == data


def test_gsi_source_keeps_the_publisher_common_id(tmp_path, monkeypatch):
    (tmp_path / "01.csv").write_text(f"lg_code,url,modified\n015172,{CSV},\n")
    item = next(item for item in build_city.load_items() if item["id"] == "evacuation_space")
    item = gsi_evacuation.with_sources(item, tmp_path)
    data = (
        "NO,共通ID,施設・場所名,住所,洪水,緯度,経度\n"
        "1,E0151700127208,内路自治会館,北海道礼文町大字香深村,1,45.389054667713,141.05373236801\n"
    ).encode()
    monkeypatch.setattr(read.site, "get_bytes", lambda url, *, same_origin: data)

    source, result = build_city.judge_item({"lg_code": "015172"}, item, date(2026, 1, 1))

    assert source.license == gsi_evacuation.LICENSE
    assert [row["ID"] for row in result.rows] == ["E0151700127208"]
    assert [row["national_key"] for row in result.rows] == ["015172:evacuation_space:id:E0151700127208"]


@pytest.fixture
def unavailable(tmp_path, monkeypatch):
    """The item with its GSI source, whose server gives no file, and a writer of the last published version."""
    (tmp_path / "01.csv").write_text(f"lg_code,url,modified\n015172,{CSV},\n")
    item = next(item for item in build_city.load_items() if item["id"] == "evacuation_space")
    item = gsi_evacuation.with_sources(item, tmp_path)
    monkeypatch.setattr(read.site, "get_bytes", lambda url, *, same_origin: b"")
    monkeypatch.setattr(build_city, "BUILD", tmp_path)
    work, data = tmp_path / "work.sqlite", f"{tmp_path}/data/"
    monkeypatch.setenv("FDL_WORKING", str(work))
    monkeypatch.setenv("FDL_DATA_PATH", data)

    def publish(url):
        columns = ", ".join(f"""'{"内路自治会館" if c["name"] == item["row_name"] else ""}' AS "{c["name"]}\""""
                            for c in item["columns"])
        with duckdb.connect() as con:
            con.execute("INSTALL ducklake; LOAD ducklake; INSTALL sqlite; LOAD sqlite")
            con.execute(f"ATTACH 'ducklake:{work}' AS lake (DATA_PATH '{data}', META_TYPE 'sqlite')")
            con.execute("CREATE SCHEMA lake.ods; CREATE SCHEMA lake.checks")
            con.execute(f"CREATE TABLE lake.ods.evacuation_space AS SELECT {columns}, 'key' AS national_key, "
                        f"'{url}' AS source_url, ['renamed_column'] AS corrections")
            code = "'015172' AS local_government_code, 'evacuation_space' AS item"
            for table, values in {
                "source": f"'t' AS title, 'f' AS file_name, '{url}' AS url, 'p' AS page_url, 'CSV' AS format, "
                          "'CC BY 4.0' AS license, DATE '2026-01-01' AS modified",
                "issue": "'stale' AS label, NULL AS column_name, 1 AS count, 'old' AS message, false AS fixed",
                "coverage": f"2 AS stage, true AS stale, '{url}' AS url, DATE '2026-01-01' AS modified, 1 AS rows",
                "readability": f"'{url}' AS url, 1 AS level, 90 AS score, 9 AS passed, 10 AS total, 0 AS not_run, "
                               "false AS forced_zero",
                "readability_rule": f"'{url}' AS url, 'r' AS rule_id, 1 AS level, true AS run, true AS passed, "
                                    "'error' AS severity, 0 AS violations",
                "readability_violation": f"'{url}' AS url, 'r' AS rule_id, '' AS sheet, 'A1' AS cell_range, "
                                         "'d' AS description",
                "original_rows": f"'{url}' AS url, 1 AS row_number, ['NO', '共通ID'] AS cells",
            }.items():
                con.execute(f"CREATE TABLE lake.checks.{table} AS SELECT {code}, {values}")
    return item, publish


def test_unavailable_gsi_source_keeps_the_published_rows_and_checks(unavailable, tmp_path):
    item, publish = unavailable
    publish(CSV)
    m = {"lg_code": "015172"}

    source, result = build_city.judge_item(m, item, date(2026, 1, 1))
    build_city.write_readability(m["lg_code"], {}, {})
    build_city.write_original_rows(m["lg_code"], {}, {})
    build_city.write_tables(m, [(item, source, result)])

    def rows(name, columns):
        return duckdb.sql(f"SELECT {columns} FROM read_parquet('{tmp_path / name}.parquet')").fetchall()

    assert rows("ods_evacuation_space", '"national_key", "出典URL", "直した箇所"') == [("key", CSV, ["renamed_column"])]
    assert rows("checks_coverage", "lg_code, item, stage, stale, modified, rows") == [
        ("015172", "evacuation_space", "2", "true", "2026-01-01", "1")]
    assert rows("checks_issue", "label, message") == [("stale", "old")]
    assert rows("checks_original_rows", "row_number, cells") == [("1", ["NO", "共通ID"])]
    assert all(len(rows(f"checks_{table}", "*")) == 1 for table in
               ("source", "readability", "readability_rule", "readability_violation"))
    assert build_city.source_state([(item, source, result)], {"evacuation_space"}) == "partial"


def test_unavailable_gsi_source_stops_the_build_without_published_rows(unavailable):
    item, publish = unavailable
    publish("https://example.org/other.csv")

    with pytest.raises(ValueError, match="No published evacuation_space rows"):
        build_city.judge_item({"lg_code": "015172"}, item, date(2026, 1, 1))


def test_gsi_source_with_valid_ids_but_missing_required_columns_stops_the_build(tmp_path, monkeypatch):
    (tmp_path / "01.csv").write_text(f"lg_code,url,modified\n015172,{CSV},\n")
    item = next(item for item in build_city.load_items() if item["id"] == "evacuation_space")
    item = gsi_evacuation.with_sources(item, tmp_path)
    data = (
        "NO,共通ID,施設・場所名,洪水,緯度,経度\n"
        "1,E0151700127208,内路自治会館,1,45.389054667713,141.05373236801\n"
    ).encode()
    monkeypatch.setattr(read.site, "get_bytes", lambda url, *, same_origin: data)

    with pytest.raises(ValueError, match="No standard evacuation site rows"):
        build_city.judge_item({"lg_code": "015172"}, item, date(2026, 1, 1))


def test_gsi_city_description_records_license_and_required_use_notes(tmp_path, monkeypatch):
    (tmp_path / "01.csv").write_text(f"lg_code,url,modified\n015172,{CSV},\n")
    item = {"id": "evacuation_space", "name": "指定緊急避難場所一覧", "name_en": "Emergency Evacuation Site List"}
    item = gsi_evacuation.with_sources(item, tmp_path)
    monkeypatch.setattr(generate, "ROOT", tmp_path)
    town = {"dataset": "rebun", "lg_code": "015172", "name": "礼文町", "prefecture": "北海道"}

    generate.city(town, [item])

    doc = yaml.safe_load((tmp_path / "cities/rebun/tabledoc.yml").read_text())
    assert doc["licenses"] == ["CC-BY-4.0", gsi_evacuation.LICENSE_DEFINITION]
    assert gsi_evacuation.ATTRIBUTION in doc["description"]["ja"]
    assert gsi_evacuation.ATTRIBUTION_EN in doc["description"]["en"]
