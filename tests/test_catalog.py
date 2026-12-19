import io
import json
from http.client import HTTPResponse, IncompleteRead

import pytest

from municipalities import catalog, read

ITEM = {"keywords": ["AED"], "excludes": [], "prefer": []}


@pytest.mark.parametrize("body", [b"complete", b"part"])
def test_download_retries_incomplete_http_body(monkeypatch, body):
    attempts = iter((b"part", body))
    waits = []

    class FakeSocket:
        def makefile(self, *_):
            return io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\n" + next(attempts))

    def open_url(*args, **kwargs):
        response = HTTPResponse(FakeSocket())
        response.begin()
        return response

    monkeypatch.setattr(catalog.site, "open_url", open_url)
    monkeypatch.setattr(catalog, "RETRY_WAITS", (30,))
    monkeypatch.setattr(catalog.time, "sleep", waits.append)
    url = "https://catalog.example.jp/parcel.zip"
    if body == b"complete":
        assert read.download(url, "ZIP") == body
    else:
        with pytest.raises(IncompleteRead):
            read.download(url, "ZIP")
    assert waits == [30]


@pytest.mark.parametrize("name", ["避難場所", "%E9%81%BF%E9%9B%A3%E5%A0%B4%E6%89%80"])
def test_arcgis_service_download_encodes_the_path_once(monkeypatch, name):
    base = "https://catalog.example.jp/arcgis/rest/services/"
    encoded = base + "%E9%81%BF%E9%9B%A3%E5%A0%B4%E6%89%80/FeatureServer"
    responses = iter(({"layers": [{"id": 4}]}, {"features": [{"id": 1}]}))
    calls = []

    def fetch(url):
        calls.append(url)
        return json.dumps(next(responses)).encode()

    monkeypatch.setattr(read, "_fetch", fetch)
    assert json.loads(read.download(f"{base}{name}/FeatureServer", "GEOJSON"))["features"] == [{"id": 1}]
    assert calls[0] == encoded + "?f=json"
    assert calls[1].startswith(encoded + "/4/query?")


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
    assert catalog._japanese_date("2026-13-01") == ""
    assert catalog._japanese_date("2026年2月30日") == ""
    assert catalog._japanese_date("電話：0285-32-8896") == ""


def test_dataeye_uses_the_first_valid_catalog_date(monkeypatch):
    page = """<title>AED | Data catalog</title>
        <tr><td>最終更新日</td><td>2026/02/30</td></tr>
        <tr><td>公開日</td><td>2026/01/05</td></tr>"""
    monkeypatch.setattr(catalog, "_fetch", lambda url: page.encode())
    assert catalog.dataeye_dataset("https://catalog.example.jp", "1").modified == "2026-01-05"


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


def test_files_named_as_the_standard_datasets():
    item = {"id": "hospital", "ods_no": 10, "keywords": ["医療機関"], "excludes": ["休日"], "prefer": []}
    package = catalog.Package("1", "都立病院の診療科目一覧", "2026-01-01", "", "", [
        catalog.Resource("data", "https://example.jp/130001_hospital.csv", "CSV", "2026-01-01"),
        catalog.Resource("meta", "https://example.jp/130001_hospital_metadata.csv", "CSV", "2026-01-01"),
    ])
    assert [r.name for r in catalog._named(item, package).resources] == ["data"]
    assert catalog._named(item, catalog.replace(package, title="休日診療所")) is None
    assert catalog._named({**item, "ods_no": None} | {"id": "x"}, package) is None


def test_own_site_accepts_a_standard_filename_under_generic_link_text(monkeypatch):
    url = "https://town.example/data/index.html"
    named = "https://town.example/293440_aed.csv?download=1"
    excluded = "https://town.example/archive/293440_aed.csv"
    extra = "https://town.example/293440_aed_metadata.csv"
    pages = {url: ("オープンデータ", [(named, "ダウンロード"), (excluded, "廃止"), (extra, "データ")])}
    monkeypatch.setattr(catalog, "_page", lambda url: pages.get(url, ("", [])))
    item = {"id": "aed", "ods_no": 8, "keywords": ["AED設置箇所"], "excludes": ["廃止"]}
    assert [package.resources[0].url for package in catalog.packages("site+" + url, "", item)] == [named]


def test_files_named_with_another_municipalitys_code_are_left_out():
    package = catalog.Package("1", "避難場所", "2026-01-01", "p", "", [
        catalog.Resource("own", "https://example.jp/015857_evacuation_space.csv", "CSV", "2026-01-01"),
        catalog.Resource("other", "https://example.jp/014028_%E5%B2%A9%E5%86%85%E7%94%BA.csv", "CSV", "2026-01-01"),
        catalog.Resource("unnamed", "https://example.jp/%E9%81%BF%E9%9B%A3%E5%A0%B4%E6%89%80.csv", "CSV", "2026-01-01"),
    ])
    other = catalog.replace(package, id="2", resources=package.resources[1:2])
    kept = catalog.owned_by("015857", [package, other])
    assert [r.name for p in kept for r in p.resources] == ["own", "unnamed"]


def test_a_document_is_taken_when_there_is_no_table():
    pdf = catalog.Package("1", "AED", "2026-01-01", "p", "", [catalog.Resource("pdf", "d", "PDF", "2026-02-01")])
    assert catalog.choose(ITEM, [pdf]).format == "PDF"
    table = catalog.Package("2", "AED", "2025-01-01", "q", "", [catalog.Resource("csv", "c", "CSV", "2025-01-01")])
    assert catalog.choose(ITEM, [pdf, table]).format == "CSV"


def test_an_archive_is_not_taken_as_a_document():
    archive = catalog.Package("1", "AED", "2026-01-01", "p", "", [catalog.Resource("zip", "z", "ZIP", "2026-02-01")])
    assert catalog.choose(ITEM, [archive]) is None
