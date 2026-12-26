import io
import json
import threading
import urllib.error
from dataclasses import replace
from http.client import HTTPResponse, IncompleteRead
from http.server import BaseHTTPRequestHandler, HTTPServer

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
    monkeypatch.setattr(catalog, "PAUSE", 0)
    monkeypatch.setattr(catalog.time, "sleep", waits.append)
    url = "https://catalog.example.jp/parcel.zip"
    if body == b"complete":
        assert read.download(url, "ZIP") == body
    else:
        with pytest.raises(IncompleteRead):
            read.download(url, "ZIP")
    assert waits == [30]


def test_download_does_not_wait_again_for_a_silent_redirect_target(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers["Host"].startswith("127.0.0.1"):  # the catalog
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{self.server.server_port}{self.path}")
                self.end_headers()
            # the file's host closes the connection without a response

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    waits = []
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setattr(catalog, "_silent_hosts", set())
    monkeypatch.setattr(catalog, "PAUSE", 0)
    monkeypatch.setattr(catalog.time, "sleep", waits.append)
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        # The connection error itself, not urllib's redirect loop error on the fifth try
        with pytest.raises(ConnectionError):
            read.download(f"{base}/first.csv", "CSV")
        assert waits == list(catalog.RETRY_WAITS)
        with pytest.raises(ConnectionError):
            read.download(f"{base}/second.csv", "CSV")
        assert waits == list(catalog.RETRY_WAITS)
        assert catalog._silent_hosts == {"localhost"}
    finally:
        server.shutdown()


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


def test_the_whole_list_is_chosen_before_a_newer_partial_one():
    every = catalog.Resource("食品等営業許可一覧（全許可）", "a", "CSV", "2026-11-19")
    monthly = catalog.Resource("食品等営業許可一覧（新規許可）", "b", "CSV", "2026-12-20")
    older = catalog.Resource("食品等営業許可一覧（新規許可）10月分", "c", "CSV", "2026-11-19")
    package = catalog.Package("1", "食品等営業許可一覧", "", "", "", [every, monthly, older])
    assert catalog._resource(package, partial=["新規"]) == every
    assert catalog._resource(replace(package, resources=[older, monthly]), partial=["新規"]) == monthly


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


def test_dataeye_reads_the_date_beside_a_header_cell(monkeypatch):
    page = """<title>AED | Data catalog</title>
        <tr><th scope="row">公開日</th> <td>2017年2月22日</td></tr>
        <tr><th scope="row">最終更新日</th> <td>2024年2月27日</td></tr>"""
    monkeypatch.setattr(catalog, "_fetch", lambda url: page.encode())
    assert catalog.dataeye_dataset("https://catalog.example.jp", "1").modified == "2024-02-27"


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


def test_a_file_with_the_sample_code_is_kept_for_its_rows_to_be_checked_but_not_a_neighbours():
    package = catalog.Package("1", "AED", "2026-01-01", "p", "", [
        catalog.Resource("neighbour", "https://example.jp/222097_aed.csv", "CSV", "2026-01-01"),
        catalog.Resource("sample code", "https://example.jp/011002_aed.csv", "CSV", "2026-01-01"),
    ])
    assert not catalog.owned_by("223441", [package])
    kept = catalog.owned_by("223441", [package], verify_rows=True)
    assert [r.name for p in kept for r in p.resources] == ["sample code"]


def test_a_document_is_taken_when_there_is_no_table():
    pdf = catalog.Package("1", "AED", "2026-01-01", "p", "", [catalog.Resource("pdf", "d", "PDF", "2026-02-01")])
    assert catalog.choose(ITEM, [pdf]).format == "PDF"
    table = catalog.Package("2", "AED", "2025-01-01", "q", "", [catalog.Resource("csv", "c", "CSV", "2025-01-01")])
    assert catalog.choose(ITEM, [pdf, table]).format == "CSV"


def test_an_archive_is_not_taken_as_a_document():
    archive = catalog.Package("1", "AED", "2026-01-01", "p", "", [catalog.Resource("zip", "z", "ZIP", "2026-02-01")])
    assert catalog.choose(ITEM, [archive]) is None


def test_dataeye_list_reads_titles_and_formats_page_by_page(monkeypatch):
    page = """<a href="https://x.example/datasets/12">
      <dl class="p-dataset-item"><dt>【市】統計書</dt><dd>概要</dd>
      <dd><span class="p-label u-bgc-xls">XLSX</span><span class="p-label u-bgc-pdf">PDF</span></dd></dl></a>"""
    pages = iter([page.encode(), b"<html></html>"])
    monkeypatch.setattr(catalog, "_fetch", lambda url: next(pages))
    [package] = catalog.dataeye_list("https://x.example", "31")
    assert (package.title, package.page_url) == ("【市】統計書", "https://x.example/datasets/12")
    assert [r.format for r in package.resources] == ["XLSX", "PDF"]


def test_listing_keeps_the_authors_of_the_municipality_in_shirasagi(monkeypatch):
    rows = [
        {"id": 1, "name": "統計書", "url": "https://s.example/dataset/1.html", "author": "甲市",
         "resources": [{"url": "https://s.example/1.xlsx", "format": "XLSX"}]},
        {"id": 2, "name": "予算書", "url": "https://s.example/dataset/2.html", "author": "乙町",
         "resources": [{"url": "https://s.example/2.pdf", "format": "PDF"}]},
        {"id": 3, "name": "人口", "url": "https://s.example/dataset/3.html", "author": "甲市 統計課",
         "resources": []},
    ]
    monkeypatch.setattr(catalog, "SHIRASAGI_HOSTS", {"s.example"})
    monkeypatch.setattr(catalog, "shirasagi_search", lambda portal, keyword: rows)
    catalog._shirasagi_all.cache_clear()
    titles = [p.title for p in catalog.listing("https://s.example", "甲市|甲市 統計課")]
    catalog._shirasagi_all.cache_clear()
    assert titles == ["統計書", "人口"]


def test_the_list_of_open_data_is_not_a_file_of_the_items_it_names(monkeypatch):
    top = "https://www.city.example.lg.jp/opendata/index"
    page = "https://www.city.example.lg.jp/opendata/aed"
    around = "オープンデータ一覧 1.オープンデータ一覧.csv 2.AED設置箇所一覧"
    index = "https://www.city.example.lg.jp/files/050207_open_data_list(1).csv"
    aed = "https://www.city.example.lg.jp/files/052027_aed(1).csv"
    pages = {top: ("オープンデータについて", [(index, around), (page, around)]),
             page: ("AED設置箇所一覧", [(aed, "CSV")])}
    monkeypatch.setattr(catalog, "_page", lambda url: pages.get(url, ("", [])))
    assert [p.id for p in catalog._site(f"site+{top}", "AED", "aed")] == [aed]
    assert index in [p.id for p in catalog._site(f"site+{top}", "オープンデータ一覧", "open_data_list")]


def test_site_listing_counts_pages_with_files_and_files_on_the_open_data_page(monkeypatch):
    pages = {
        "https://city.example/opendata/": ("オープンデータ", [
            ("https://city.example/opendata/list.csv", "オープンデータ一覧 2026年4月1日"),
            ("https://city.example/opendata/aed/", "AED"),
            ("https://city.example/docs/1/", "小樽市オープンデータ【防災】"),
            ("https://city.example/docs/2/", "市長の部屋"),
            ("https://city.example/docs/3/", "人口統計"),
            ("https://city.example/docs/4/", "申請書"),
            ("https://city.example/opendata/rule.pdf", "オープンデータ利用規約"),
            ("https://city.example/rss.xml", "RSS"),
        ]),
        # The top page links to page 4: the website's menu, not what the open data page is about
        "https://city.example/": ("市", [("https://city.example/docs/4/", "申請書")]),
        "https://city.example/opendata/aed/": ("AED", [("https://city.example/opendata/aed.xlsx", "AED")]),
        "https://city.example/docs/1/": ("防災", [
            ("https://city.example/docs/1/shelter.csv", "避難所"), ("https://city.example/docs/1/map.pdf", "地図"),
        ]),
        "https://city.example/docs/2/": ("市長", [("https://city.example/docs/2/a.pdf", "日程")]),
        "https://city.example/docs/3/": ("人口", [("https://city.example/docs/3/a.xlsx", "人口")]),
        "https://city.example/docs/4/": ("申請書", [("https://city.example/docs/4/a.xlsx", "申請書")]),
    }
    monkeypatch.setattr(catalog, "_page", lambda url: pages.get(url, ("", [])))
    monkeypatch.setattr(catalog, "_anchors", lambda url: pages.get(url, ("", []))[1])
    found = {(p.title, p.page_url, tuple(r.format for r in p.resources))
             for p in catalog.listing("site+https://city.example/opendata/", "")}
    assert found == {
        ("オープンデータ一覧 2026年4月1日", "https://city.example/opendata/", ("CSV",)),
        ("AED", "https://city.example/opendata/aed/", ("XLSX",)),
        ("防災", "https://city.example/docs/1/", ("CSV", "PDF")),
        ("人口", "https://city.example/docs/3/", ("XLSX",)),
    }


def test_site_listing_takes_a_page_sorted_in_two_ways_as_one(monkeypatch):
    top = "https://city.example/opendata/index.php"
    pages = {
        top: ("カタログ", [(f"{top}?sort=a", "オープンデータ 名前順"), (f"{top}?sort=b", "オープンデータ 日付順")]),
        f"{top}?sort=a": ("カタログ", [("https://city.example/1.csv", "1"), ("https://city.example/2.csv", "2")]),
        f"{top}?sort=b": ("カタログ", [("https://city.example/2.csv", "2"), ("https://city.example/3.csv", "3")]),
    }
    monkeypatch.setattr(catalog, "_page", lambda url: pages.get(url, ("", [])))
    monkeypatch.setattr(catalog, "_anchors", lambda url: pages.get(url, ("", []))[1])
    [found] = catalog.listing(f"site+{top}", "")
    assert [r.url[-5:] for r in found.resources] == ["1.csv", "2.csv", "3.csv"]


def test_site_listing_refuses_an_unread_open_data_page(monkeypatch):
    monkeypatch.setattr(catalog, "_page", lambda url: ("", []))
    with pytest.raises(OSError):
        catalog.listing("site+https://city.example/opendata/", "")


def ckan_row(name, title, url, modified="2026-01-01T00:00:00"):
    return {"id": name, "name": name, "title": title, "metadata_modified": modified,
            "resources": [{"name": title, "url": url, "format": "CSV"}],
            "organization": {"name": "112011", "title": "川越市"}}


def test_ckan_is_listed_once_for_every_item(monkeypatch):
    rows = [ckan_row("a", "市内のAED設置箇所と利用状況", "https://c.example.jp/1.csv"),
            ckan_row("b", "ＡＥＤ設置箇所", "https://c.example.jp/2.csv"),
            ckan_row("c", "福祉", "https://c.example.jp/112011_hospital.csv")]
    asked = []

    def get(url):
        asked.append(url)
        start = int(url.rsplit("start=", 1)[1])
        return {"result": {"count": 3, "results": rows[start:start + 2]}}

    monkeypatch.setattr(catalog, "_get", get)
    portal = "https://once.example.jp"
    hospital = {"id": "hospital", "ods_no": 1, "keywords": ["病院"], "excludes": [], "prefer": []}
    # The same day: the title nearest to the word
    assert catalog.find(portal, "112011", ITEM).url == "https://c.example.jp/2.csv"
    assert catalog.find(portal, "112011", hospital).url == "https://c.example.jp/112011_hospital.csv"
    assert len(catalog.listing(portal, "112011")) == 3
    assert len(asked) == 2 and not any("q=AED" in url for url in asked)


def refusal(url, code=403):
    return urllib.error.HTTPError(url, code, "", {}, None)


def test_a_refused_request_is_not_repeated(monkeypatch):
    asked, waits = [], []

    def open_url(request, timeout):
        asked.append(request.full_url)
        raise refusal(request.full_url)

    monkeypatch.setattr(catalog.site, "open_url", open_url)
    monkeypatch.setattr(catalog.time, "sleep", waits.append)
    for name in ("a", "b"):
        with pytest.raises(urllib.error.HTTPError):
            read.download(f"https://refused.example.jp/{name}.csv", "CSV")
    assert len(asked) == 2
    assert len(waits) == 1 and 0 < waits[0] <= catalog.PAUSE


@pytest.mark.parametrize(("url", "code", "answer", "refused"), [
    ("https://p.example.jp/a.csv", 403, 403, True),
    ("https://p.example.jp/a.csv", 403, 200, False),  # only this file
    ("https://p.example.jp/a.csv", 404, 403, False),
    ("https://files.example.jp/a.csv", 403, 403, False),
])
def test_a_catalog_that_refuses_everything_stops_the_municipality(monkeypatch, url, code, answer, refused):
    def fetch(asked):
        if answer != 200:
            raise refusal(asked, answer)
        return b"{}"

    monkeypatch.setattr(catalog, "_fetch", fetch)
    assert catalog.refuses("https://p.example.jp", refusal(url, code)) is refused
    assert catalog.refuses("", OSError("reset")) is False


def test_harp_reads_a_municipality_with_one_request(monkeypatch):
    base = "https://www.harp.lg.jp/opendata"

    def dataset(number, title, publisher, *files):
        return {
            "id": number, "name": title, "url": f"{base}/dataset/{number}.html", "updated": "2026-02-01T10:00:00+09:00",
            "author": "総務課", "groups": [{"name": f"北海道オープンデータポータルサイト/{publisher}"}],
            "resources": [{
                "name": name, "format": name.rsplit(".", 1)[1].upper(), "updated": "2026-01-01T10:00:00+09:00",
                "url": f"{base}/fs/{number}/{name}", "download_url": f"{base}/dataset/{number}/resource/{i}/{name}",
                "license": {"name": "表示（CC BY）"},
            } for i, name in enumerate(files)],
        }

    rows = [
        dataset(1, "剣淵町オープンデータ AED設置箇所一覧", "剣淵町", "01.xlsx", "01.csv", "01.pdf"),
        dataset(2, "管内の避難場所【北海道】", "北海道/総務部", "014656_剣淵町_避難場所.csv", "014648_和寒町_避難場所.csv"),
        dataset(3, "剣淵町と隣町のAED設置箇所一覧", "和寒町", "02.csv"),
    ]
    requests = []

    def get(url):
        requests.append(url)
        return {"result": {"count": len(rows), "results": rows}}

    monkeypatch.setattr(catalog, "_get", get)
    catalog._harp.cache_clear()
    try:
        assert catalog.kind(catalog.HARP) == "harp"
        aed = catalog.packages(catalog.HARP, "剣淵町", {"id": "aed", "keywords": ["AED"], "excludes": []})
        assert [(p.organization_name, p.resources[0].url) for p in aed] == [
            ("剣淵町", f"{base}/dataset/1/resource/1/01.csv"), ("剣淵町", f"{base}/dataset/1/resource/0/01.xlsx")]
        # The prefecture's file is offered without a publisher; its file name says whose it is
        shelters = catalog.packages(catalog.HARP, "剣淵町", {"id": "shelter", "keywords": ["避難場所"], "excludes": []})
        assert {p.organization_name for p in shelters} == {""}
        assert [p.id for p in catalog.owned_by("014656", shelters)] == [f"{base}/dataset/2/resource/0/014656_剣淵町_避難場所.csv"]
        # The list of the municipality's datasets has only its own
        assert [p.id for p in catalog.listing(catalog.HARP, "剣淵町")] == ["1"]
        assert len(requests) == 1

        rows *= 200
        catalog._harp.cache_clear()
        monkeypatch.setattr(catalog, "_get", lambda url: {"result": {"count": 600, "results": rows[:500]}})
        with pytest.raises(ValueError):
            catalog._harp("剣淵町")
    finally:
        catalog._harp.cache_clear()
