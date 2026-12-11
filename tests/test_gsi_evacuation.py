import csv
from datetime import date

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


def test_unavailable_gsi_source_stops_the_item_build(tmp_path, monkeypatch):
    (tmp_path / "01.csv").write_text(f"lg_code,url,modified\n015172,{CSV},\n")
    item = next(item for item in build_city.load_items() if item["id"] == "evacuation_space")
    item = gsi_evacuation.with_sources(item, tmp_path)
    monkeypatch.setattr(read.site, "get_bytes", lambda url, *, same_origin: None)

    with pytest.raises(OSError, match="Unable to read GSI CSV for municipality 01517"):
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
