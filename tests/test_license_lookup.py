import threading
from dataclasses import replace

import pytest

from municipalities import catalog, license_lookup as lookup, license_observation as audit, site

PAGE = "https://city.example.jp/opendata/"
FILE = PAGE + "aed.csv"
LINK = '<a href="aed.csv">AED</a>'
RULE = "このページで公開されているデータはクリエイティブ・コモンズ表示4.0国際の下に提供されています。"
SOURCE = catalog.Source("AED", "aed.csv", FILE, "CSV", "", PAGE, "")


def resolve(html, others=None):
    pages = {PAGE: html, **(others or {})}
    return lookup.lookup(PAGE, FILE, lambda url: (url, pages.get(url, "")))


def test_selected_row_overrides_other_licenses():
    body = (
        '<table><tr><td><a href="other.csv">other</a>CC BY 2.1</td></tr>'
        "<tr><td>" + LINK + '</td><td><a href="https://creativecommons.org/licenses/by/4.0/">'
        '<img alt="ライセンス"></a></td></tr></table>'
    )
    assert resolve(body) == lookup.Finding("file", "CC-BY-4.0", PAGE)
    assert not resolve(body.replace("https://creativecommons.org/licenses/by/4.0/", "x")).license
    assert not resolve(body + "<tr><td>" + LINK + " CC BY 2.1</td></tr>").license


@pytest.mark.parametrize("text", ["個別に確認", "無断転載禁止", "CC BY-NC", "CC BY 3.0", "CC BY 4.0日本"])
def test_ambiguous_or_restricted(text):
    assert not resolve(LINK + RULE + text).license


def test_own_file_and_visible_text():
    assert resolve(LINK + "営利・非営利を問わず" + RULE).license == "CC-BY-4.0"
    assert not resolve("<script>" + RULE + "</script>" + LINK).license
    assert not resolve(RULE).license
    assert resolve(LINK + "<tr><td>ライセンス</td><td>CC BY</td></tr>").license == "CC-BY"


def test_common_terms_require_explicit_scope_and_same_site():
    root = "https://city.example.jp/"
    pages = {
        root: '<a href="/terms">利用規約</a>',
        root + "terms": "オープンデータはCC BY 4.0のもとで提供しています。",
    }
    assert resolve(LINK, pages) == lookup.Finding("policy", "CC-BY-4.0", root + "terms", root + "terms")
    assert not resolve(LINK, {**pages, root + "terms": "参考例 CC BY 4.0"}).license
    assert not resolve(
        LINK, {**pages, root: '<a href="https://outside.example.jp/terms">利用規約</a>'}
    ).license
    assert resolve(LINK + " ライセンス CC BY 2.1 JP", pages).license == "CC-BY-2.1-JP"


def test_pdf_terms_are_not_a_license_when_only_compatible():
    text = LINK + '<a href="terms.pdf">オープンデータ利用規約</a>'
    policy = "オープンデータ利用規約　本サイトのコンテンツはクリエイティブ・コモン ズ・ライセンス表示 4.0の下で提供されています。"
    assert resolve(text, {PAGE + "terms.pdf": policy}).license == "CC-BY-4.0"
    assert not resolve(text, {PAGE + "terms.pdf": policy + "互換性"}).license


def test_shared_portal_fallback_only_for_a_direct_file_without_its_own_label():
    root = "https://miyagi.dataeye.jp"
    file = root + "/resource_download/123"
    url = root + "/resources/123"
    policy = root + "/pages/terms"
    pages = {
        url: '<a href="/resource_download/123">DL</a>このリソースの情報<a href="/pages/terms">利用規約</a>',
        policy: "注があるものを除いて、クリエイティブ・コモンズ・ライセンスの表示4.0国際により利用できます。",
    }

    def result():
        return lookup.lookup(root + "/datasets/22", file, lambda x: (x, pages.get(x, "")))

    assert result() == lookup.Finding("policy", "CC-BY-4.0", url, policy)
    pages[url] += "ライセンスは別途確認"
    assert not result().license
    pages[url] = pages[url].split("ライセンス")[0].replace("resource_download", "resource_link")
    assert not result().license


def test_enrich_preserves_configured_and_archive_labels(monkeypatch):
    monkeypatch.setattr(lookup, "read_html", lambda url: (url, LINK + RULE))
    updated = lookup.enrich(SOURCE)
    assert updated.license == "CC-BY-4.0" and updated.license_origin == "page"
    assert audit.valid(audit.inspect(updated))
    assert audit.valid(audit.inspect(replace(updated, license_origin="policy")))
    assert lookup.enrich(replace(SOURCE, license="explicit")).license == "explicit"
    assert not lookup.enrich(replace(SOURCE, url="https://other.example.jp/aed.csv")).license


def test_optional_metadata_denial_is_not_a_download_failure(monkeypatch):
    class Host:
        lock = threading.Lock()

        def allows(self, url):
            return False

    monkeypatch.setattr(site, "_host", lambda url: Host())
    monkeypatch.setattr(site.observations, "request_failure", lambda *a: pytest.fail())
    assert site.get(PAGE, optional=True) == ("", "")
    assert site.get_bytes(PAGE, optional=True) == b""


def test_index_reaches_a_named_policy_without_assuming_the_index_license_applies():
    landing = PAGE + "index.html"
    file_page = LINK + '<a href="index.html">市オープンデータ</a>'
    pages = {landing: '<a href="terms.pdf">市オープンデータ利用規約</a>' + RULE}
    assert not resolve(file_page, pages).license
    pages[PAGE + "terms.pdf"] = (
        "市オープンデータ利用規約 当サイトのコンテンツはCC BY 4.0の下で提供されています。"
    )
    assert resolve(file_page, pages).status == "policy"


def test_harp_reuses_discovery_and_rejects_related_towns(monkeypatch):
    page = "https://www.harp.lg.jp/opendata/dataset/1283.html"
    url = page.removesuffix(".html") + "/resource/2162/AED.csv"
    calls = []

    def read(link, **kwargs):
        calls.append(link)
        assert kwargs == dict(html_only=True, same_origin=True)
        return link, f"""
            <title>AED一覧【幌延町】 - 北海道オープンデータポータルサイト</title>
            <div class="icons"><span class="license"><img alt="表示（CC BY）"></span>
              <a class="download" href="{url}">AED</a></div>
            <div class="icons"><span class="license"><img alt="CC BY-NC"></span>
              <a class="download" href="{url}.xlsx">別資料</a></div>"""

    monkeypatch.setattr(site, "get", read)
    catalog.harp_html.cache_clear()
    catalog._cached_page.cache_clear()
    try:
        packages = catalog._site("site+" + page, "AED")
        assert not catalog.owned_by("014842", packages)
        source = catalog.choose({}, catalog.owned_by("015202", packages))
        assert source.url == url
        assert audit.inspect(lookup.enrich(source))["terms"] == ["CC-BY"]
        assert calls == [page]
        shared = read(page, html_only=True, same_origin=True)[1].replace("幌延町", "北海道")
        monkeypatch.setattr(site, "get", lambda *a, **kw: (page, shared))
        catalog.harp_html.cache_clear()
        catalog._cached_page.cache_clear()
        assert catalog.owned_by("014842", catalog._site("site+" + page, "AED"))
    finally:
        catalog.harp_html.cache_clear()
        catalog._cached_page.cache_clear()


def test_harp_survey_resumes_without_caching_an_outage_as_missing(tmp_path, monkeypatch):
    import json
    from scripts import recheck_harp

    root = "https://www.harp.lg.jp/opendata/dataset/"
    rows = [dict(code=code, item="aed", page=root + n + ".html", file=root + n + "/resource/1/a.csv")
            for n, code in [("1", "014842"), ("2", "015202"), ("2", "014842")]]
    calls = []

    def page(url):
        calls.append(url)
        if len(calls) == 2:
            return "", [], {}, []
        return "AED【幌延町】 - 北海道オープンデータポータルサイト", [("link", "")], {
            r["file"]: "CC-BY" for r in rows if r["page"] == url
        }, []

    monkeypatch.setattr(catalog, "_cached_page", page)
    out = tmp_path / "survey.jsonl"
    assert recheck_harp.recheck(rows, out) == rows[1]["page"]
    assert recheck_harp.recheck(rows, out) is None
    assert calls == [r["page"] for r in rows]
    results = [json.loads(line) for line in out.read_text().splitlines()]
    assert [r["license"] for r in results] == ["", "CC-BY", ""]
    assert all(r["file_label"] == "CC-BY" for r in results)


def test_harp_source_url_uses_the_final_dataset_and_exact_resource(monkeypatch):
    root = "https://www.harp.lg.jp/opendata/dataset/"
    source = root + "1691/resource/3842/source-url"
    page = root + "600.html"
    html = """<title>【足寄町】AED一覧 - 北海道オープンデータポータルサイト</title>
      <div class="icons"><span class="license"><img alt="CC BY"></span>
      <a class="download" href="600/resource/910/aed.xlsx">AED</a></div>"""
    monkeypatch.setattr(site, "get", lambda *a, **kw: (page, html))
    catalog.harp_html.cache_clear()
    catalog._cached_page.cache_clear()
    try:
        assert catalog.harp_metadata(source) == ("足寄町", {root + "600/resource/910/aed.xlsx": "CC-BY"})
        monkeypatch.setattr(site, "get", lambda *a, **kw: ("https://elsewhere.jp/600.html", html))
        catalog.harp_html.cache_clear()
        catalog._cached_page.cache_clear()
        assert catalog.harp_metadata(source) == ("", {})
    finally:
        catalog.harp_html.cache_clear()
        catalog._cached_page.cache_clear()
