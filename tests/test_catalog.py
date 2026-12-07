import json

from municipalities import catalog, read

ITEM = {"keywords": ["AED"], "excludes": [], "prefer": []}


def test_kind_follows_the_portal():
    assert catalog.kind("https://data.bodik.jp") == "ckan"
    assert catalog.kind("https://miyagi.dataeye.jp") == "dataeye"
    assert catalog.kind("https://opendata.pref.saitama.lg.jp") == "dataeye"
    assert catalog.kind("https://hub.arcgis.com") == "arcgis"
    assert catalog.kind("https://city-shibuya-data.opendata.arcgis.com") == "arcgis"


def test_titles_match_in_full_width_too():
    assert catalog._matches(ITEM, "【石巻市】ＡＥＤ設置箇所一覧")


def test_the_newest_csv_is_chosen():
    package = catalog.Package("1", "AED", "2026-01-01", "", "", [
        catalog.Resource("old", "a", "CSV", "2025-01-01"),
        catalog.Resource("new", "b", "XLSX", "2026-01-01"),
        catalog.Resource("same day", "c", "CSV", "2026-01-01"),
        catalog.Resource("pdf", "d", "PDF", "2026-02-01"),
    ])
    assert catalog._resource(package).name == "same day"


def test_points_get_latitude_and_longitude():
    data = json.dumps({"features": [
        {"properties": {"名称": "A小学校"}, "geometry": {"type": "Point", "coordinates": [134.4, 34.8]}},
    ]}).encode()
    assert read.read(data, "GEOJSON").rows == [["名称", "緯度", "経度"], ["A小学校", "34.8", "134.4"]]


def test_dates_in_either_style():
    assert catalog._japanese_date("2026年2月9日") == "2026-02-09"
    assert catalog._japanese_date("2017-07-06") == "2017-07-06"
    assert catalog._japanese_date("") == ""


def test_excel_by_signature():
    import io
    import openpyxl
    book = openpyxl.Workbook()
    book.active.append(["施設名", "緯度"])
    out = io.BytesIO()
    book.save(out)
    assert read.read(out.getvalue(), "XLS").rows[0] == ["施設名", "緯度"]


def test_site_kind_and_link_text():
    assert catalog.kind("site+https://www.city.example.lg.jp/opendata/") == "site"
    assert catalog._text("<td>AED\n  一覧</td> <td>2025年5月1日</td>") == "AED 一覧 2025年5月1日"
