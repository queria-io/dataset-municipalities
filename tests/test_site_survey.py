import csv

from municipalities import site_survey
from municipalities.site_survey import Site

TOP = "https://www.city.example.lg.jp/"
LIST = "https://www.city.example.lg.jp/opendata.html"


def answer(monkeypatch, pages: dict[str, str], status: str = "not_found") -> list[str]:
    """Pages that open; every other URL answers the status. Returns the URLs asked."""
    asked = []

    def page(url, **_):
        asked.append(url)
        return ("open", url, pages[url]) if url in pages else (status, "", "")

    monkeypatch.setattr(site_survey.site, "page", page)
    monkeypatch.setattr(site_survey.site, "sitemap", lambda *args, **kwargs: [])
    monkeypatch.setattr(site_survey, "_silent", set())
    monkeypatch.setattr(site_survey, "_fronts", {})
    site_survey.ckan_root.cache_clear()
    site_survey.shirasagi.cache_clear()
    return asked


def known(url, status="open", opened="2026-11-02"):
    return Site("012131", url, "前の題名", "site", "list", status, "2026-11-02", opened, "2026-11-02")


def refresh(previous, seeds=None):
    seeds = seeds or {"012131": {row.url: (row.title, row.found_from) for row in previous}}
    return site_survey.refresh(seeds, {"012131": TOP}, previous, "2026-12-02")


def test_a_moved_page_is_found_from_the_website(monkeypatch):
    new = TOP + "data/opendata.html"
    answer(monkeypatch, {TOP: '<a href="/data/opendata.html">オープンデータ</a>', new: "<title>オープンデータ</title>"})
    rows = {row.url: row for row in refresh([known(LIST)])}
    assert (rows[LIST].status, rows[LIST].last_opened_on, rows[LIST].kind) == ("not_found", "2026-11-02", "site")
    assert (rows[new].status, rows[new].found_from, rows[new].first_found_on) == ("open", "top", "2026-12-02")


def test_a_new_catalog_linked_from_the_page_is_found(monkeypatch):
    portal = "https://data.city.example.jp"
    answer(monkeypatch, {
        LIST: f'<a href="{portal}/">データカタログ</a>', portal + "/": "<title>カタログ</title>",
        portal + "/api/3/action/package_search?rows=0": '{"success": true}',
    })
    rows = {row.url: row for row in refresh([known(LIST)])}
    assert (rows[portal].kind, rows[portal].found_from) == ("ckan", LIST)
    assert (rows[LIST].first_found_on, rows[LIST].last_opened_on) == ("2026-11-02", "2026-12-02")


def test_a_page_leading_to_a_catalog_on_another_host_stays(monkeypatch):
    portal = "https://catalog.example.jp"
    answer(monkeypatch, {
        LIST: f'<a href="{portal}/dataset/aed">AED</a>',
        portal + "/api/3/action/package_search?rows=0": '{"success": true}',
    })
    assert {row.url: row.kind for row in refresh([known(LIST)])} == {LIST: "site", portal: "ckan"}


def test_one_page_is_kept_for_a_linked_website(monkeypatch):
    portal = "https://opendata.example.org/"
    answer(monkeypatch, {
        LIST: f'<a href="{portal}terms">利用規約</a><a href="{portal}">オープンデータ</a>',
        portal: "<title>オープンデータ</title>", portal + "terms": "<title>オープンデータ利用規約</title>",
    })
    assert [row.url for row in refresh([known(LIST)])] == [LIST, portal]


def test_links_are_followed_from_listed_pages_only(monkeypatch):
    linked = "https://portal.pref.example.jp/terms/"
    answer(monkeypatch, {
        LIST: "", linked: '<a href="https://opendata.example.org/">オープンデータ用語集</a>',
        "https://opendata.example.org/": "<title>オープンデータ</title>",
    })
    seeds = {"012131": {linked: ("規約", LIST)}}
    assert [row.url for row in refresh([], seeds)] == [linked]


def test_a_shared_catalog_is_asked_once(monkeypatch):
    asked = answer(monkeypatch, {"https://data.bodik.jp": "<title>BODIK</title>"})
    urls = {code: f"https://data.bodik.jp/organization/{code}" for code in ("012025", "012033", "012041")}
    rows = site_survey.refresh({code: {url: ("", "list")} for code, url in urls.items()}, {}, [], "2026-12-02")
    assert {row.url: (row.status, row.kind) for row in rows} == {url: ("open", "ckan") for url in urls.values()}
    assert asked == ["https://data.bodik.jp"]


def test_a_host_without_an_answer_is_asked_once(monkeypatch):
    asked = answer(monkeypatch, {}, status="no_response")
    [row] = refresh([known(LIST)])
    assert (row.status, row.last_opened_on) == ("no_response", "2026-11-02")
    assert asked == [LIST]


def test_governments_left_out_of_time_keep_their_rows(monkeypatch):
    asked = answer(monkeypatch, {})
    previous = [known(LIST)]
    assert site_survey.refresh({"012131": {LIST: ("", "list")}}, {}, previous, "2026-12-02", budget=-1) == previous
    assert asked == []


def test_a_government_new_in_a_shared_catalog_gets_a_site(monkeypatch):
    answer(monkeypatch, {"https://data.bodik.jp": "<title>BODIK</title>"})
    directory = [
        {"code": "012025", "sites": [{"url": "https://odcs.bodik.jp/012025/"}]},
        {"code": "012033", "sites": [{"url": LIST}]},
    ]
    [row] = site_survey.newly_listed({"data.bodik.jp": {"012025", "012033"}}, directory, "2026-12-02")
    assert (row.lg_code, row.url, row.kind, row.found_from) == ("012033", "https://data.bodik.jp", "ckan", "catalog")


def test_a_link_that_is_not_a_url_is_skipped():
    assert site_survey.anchors(TOP, '<a href="//＃">a</a><a href="/b">b</a>') == [(TOP + "b", "b")]


def test_a_failure_of_one_government_keeps_its_rows(monkeypatch):
    def survey(code, *_):
        if code == "012131":
            raise ValueError("unexpected page")
        return {LIST: ("open", "site", "", "list")}

    monkeypatch.setattr(site_survey, "survey", survey)
    previous = [known(LIST)]
    kept, new = refresh(previous, {"012131": {}, "012149": {}})
    assert (kept, new.lg_code) == (previous[0], "012149")


def test_every_shared_portal_is_known():
    with (site_survey.ROOT / "portals.csv").open(encoding="utf-8", newline="") as source:
        shared = [row["portal"] for row in csv.DictReader(source) if row["prefecture"] and not row["lg_code"]]
    assert all(site_survey.shared_portal(url) for url in shared)
