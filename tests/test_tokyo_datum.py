from pathlib import Path

import pytest

from municipalities import tky2jgd

PARAMETERS = (Path(__file__).parent.parent / "items/kosai-tky2jgd.par").read_bytes()


def _row(latitude, longitude):
    return {"緯度": latitude, "経度": longitude, "_fixes": ["missing_code"]}


def test_points_on_the_old_datum_move_to_the_world_geodetic_system():
    rows, issues = tky2jgd.convert_rows([_row("34.70944337", "137.5447723"), _row("", "")], PARAMETERS)
    assert (rows[0]["緯度"], rows[0]["経度"]) == ("34.71274541", "137.54177224")
    assert rows[0]["_fixes"] == ["missing_code", "tokyo_datum"]
    assert rows[1] == _row("", "")
    assert [(i.label, i.count) for i in issues] == [("tokyo_datum", 1)]


def test_a_point_outside_the_municipality_is_blanked():
    rows, issues = tky2jgd.convert_rows([_row("34.43252153", "137.2909733")], PARAMETERS)
    assert rows == [{"緯度": "", "経度": "", "_fixes": ["missing_code", "coordinate_outside_area"]}]
    assert [(i.label, i.count) for i in issues] == [("coordinate_outside_area", 1)]


def test_datum_conversion_retains_keys_for_rows_distinguished_by_coordinates(monkeypatch):
    from datetime import date

    from scripts import build_city

    item = next(item for item in build_city.load_items() if item["id"] == "aed")
    source = next(source for source in item["sources"] if source["lg_code"] == "252018")
    original = {key: value for key, value in source.items() if key != "tky2jgd_parameters"}
    csv_text = (
        "全国地方公共団体コード,名称,所在地_連結表記,設置位置,緯度,経度\n"
        "252018,検証用施設,○○市中央,玄関,34.9652,135.9377\n"
        "252018,検証用施設,○○市中央,玄関,34.9653,135.9377\n"
    )
    monkeypatch.setattr(build_city.read, "download", lambda *args: csv_text.encode())
    monkeypatch.setattr(build_city.file_dates, "enrich", lambda code, source: source)
    municipality = {"lg_code": "252018"}
    today = date(2026, 12, 29)

    _, before = build_city.judge_item(municipality, item | {"sources": [original]}, today)
    _, after = build_city.judge_item(municipality, item, today)

    keys = [row["national_key"] for row in before.rows]
    assert len(set(keys)) == 2
    assert [row["national_key"] for row in after.rows] == keys
    assert all("tokyo_datum" in row["_fixes"] for row in after.rows)


def test_listed_names_keep_the_published_coordinates():
    rows = [_row("34.70944337", "137.5447723") | {"名称": name} for name in ("変換する施設", "世界測地系の施設")]
    converted, issues = tky2jgd.convert_rows(rows, PARAMETERS, "名称", ["世界測地系の施設"])
    assert "tokyo_datum" in converted[0]["_fixes"]
    assert converted[1] == rows[1]
    assert [(i.label, i.count) for i in issues] == [("tokyo_datum", 1)]


def test_a_listed_name_missing_from_the_file_stops_the_build():
    with pytest.raises(ValueError, match="無くなった施設"):
        tky2jgd.convert_rows([_row("34.70944337", "137.5447723") | {"名称": "施設"}], PARAMETERS, "名称", ["無くなった施設"])


def test_only_the_listed_names_are_converted():
    rows = [_row("34.70944337", "137.5447723") | {"名称": name} for name in ("旧測地系の施設", "世界測地系の施設")]
    converted, issues = tky2jgd.convert_rows(rows, PARAMETERS, "名称", only=["旧測地系の施設"])
    assert "tokyo_datum" in converted[0]["_fixes"]
    assert converted[1] == rows[1]
    assert [(i.label, i.count) for i in issues] == [("tokyo_datum", 1)]


def test_only_the_listed_municipalities_of_a_prefecture_file_are_converted():
    rows = [_row("34.70944337", "137.5447723") | {tky2jgd.CODE: code} for code in ("222216", "221309")]
    converted, issues = tky2jgd.convert_rows(rows, PARAMETERS, codes=["222216"])
    assert "tokyo_datum" in converted[0]["_fixes"]
    assert converted[1] == rows[1]
    assert [(i.label, i.count) for i in issues] == [("tokyo_datum", 1)]


def test_a_listed_code_missing_from_the_file_stops_the_build():
    rows = [_row("34.70944337", "137.5447723") | {tky2jgd.CODE: "221309"}]
    with pytest.raises(ValueError, match="222216"):
        tky2jgd.convert_rows(rows, PARAMETERS, codes=["222216"])
