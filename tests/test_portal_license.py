import json

import pytest

from municipalities import catalog, portal_license


@pytest.mark.parametrize(("name", "expected"), [
    ("CC BY 4.0（クリエイティブ・コモンズ表示4.0国際）", "CC-BY-4.0"),
    ("PDL1.0（公共データ利用規約第1.0版）", "PDL-1.0"),
    ("CC BY 2.1 JP（クリエイティブ・コモンズアトリビューション2.1）", "CC-BY-2.1-JP"),
    ("CC BY（クリエイティブ・コモンズ表示）", "CC-BY"),
    ("いかなる権利も保有しない（CC 0）", "CC0-1.0"),
    ("CC0（クリエイティブ・コモンズ）", "CC0-1.0"),
    ("表示-改変禁止（CC BY-ND）", "CC-BY-ND"),
    ("表示-非営利-改変禁止（CC BY-NC-ND）", "CC-BY-NC-ND"),
    ("表示（CC BY-NC）", ""),
    ("CC BY（クリエイティブ・コモンズ表示4.0国際）", ""),
    ("一部を除き CC BY 4.0", ""),
])
def test_labels(name, expected):
    assert portal_license.label(name) == expected


def test_dataeye_matches_resource_id_host_and_explicit_row():
    base = "https://miyagi.dataeye.jp"
    page, file = base + "/resources/42", base + "/resource_download/42"
    html = """<a href="/resource_link/42">外部サイト</a>
    <table><tr><td>説明</td><td>CC BY 4.0</td></tr>
    <tr><th scope="row">ライセンス</th><td><span>PDL1.0（公共データ利用規約第1.0版）</span></td></tr></table>
    <footer>CC BY 2.1 JP</footer>"""
    assert portal_license.detect(page, html, file) == "PDL-1.0"
    assert not portal_license.detect(page, html, file + "1")
    assert not portal_license.detect(page, html, file.replace("miyagi", "iwate"))
    assert not portal_license.detect(page, html.replace("link/42", "link/43"), file)
    assert not portal_license.detect(page, html.replace("ライセンス", "その他"), file)
    assert not portal_license.detect(page, html + "<tr><td>ライセンス</td><td>CC BY</td></tr>", file)
    assert not portal_license.detect(base + "/datasets/42", html, file)


def test_okayama_uses_the_same_resource_id_on_the_city_subdomain():
    base = "https://www.okayama-opendata.jp"
    page, file = base + "/resources/21", base + "/resource_download/21"
    html = """<a href="https://soja.dataeye.jp/resource_download/21">ダウンロード</a>
    <tr><td>ライセンス</td><td>クリエイティブ・コモンズ表示</td></tr>"""
    assert portal_license.detect(page, html, file) == "CC-BY"
    assert not portal_license.detect(page, html.replace(".jp/", ".jp.example/"), file)


def test_shirasagi_file_level_icon_matches_data_url_or_download_href():
    base = "https://opendata.pref.shizuoka.jp"
    page = base + "/dataset/fuji-123.html"
    html = """<div class="icons"><span class="license"><img alt="表示（CC BY）" /></span>
    <div><a class="download" data-url="/fs/1/x.csv" href="/a.csv">ダウンロード</a></div></div>
    <div class="icons"><span class="license"><img alt="表示-改変禁止（CC BY-ND）" /></span>
    <div><a class="download" href="/b.csv">ダウンロード</a></div></div>"""
    assert portal_license.detect(page, html, base + "/fs/1/x.csv") == "CC-BY"
    assert portal_license.detect(page, html, base + "/b.csv") == "CC-BY-ND"
    assert not portal_license.detect(page, html, base + "/fs/2/x.csv")
    assert not portal_license.detect(page, html.replace("b.csv", "a.csv"), base + "/a.csv")
    assert not portal_license.detect(page, html.replace("license", "policy"), base + "/a.csv")


def test_shirasagi_selects_the_exact_resource_and_keeps_the_terms_link():
    terms = "https://creativecommons.org/licenses/by-nd/4.0/"
    packages = catalog._shirasagi_packages([dict(id=1, name="x", url="y", resources=[
        {"format": "PDF", "url": "a", "license": {"name": "CC BY"}},
        {"format": "CSV", "url": "b", "license": {"name": "表示-改変禁止（CC BY-ND）", "url": terms}},
    ])])
    selected = catalog.choose({}, packages)
    assert selected.license == "CC-BY-ND" and selected.license_origin == "catalog"
    assert selected.license_terms == ("CC-BY-ND", terms)


def test_arcgis_matches_same_item_and_file_and_normalizes_licenseinfo(monkeypatch):
    item = "a" * 32
    record = dict(id=item, title="AED", type="CSV",
                  licenseInfo='<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>')
    monkeypatch.setattr(catalog, "arcgis_search", lambda *_: [record])
    source = catalog.choose({}, catalog._arcgis(catalog.ARCGIS, "", "AED"))
    assert source.license == "CC-BY-4.0"
    assert source.license_origin == "catalog" and source.license_terms == ("CC-BY-4.0",)
    assert portal_license.detect(source.page_url, json.dumps(record), source.url) == "CC-BY-4.0"
    assert not portal_license.detect(source.page_url, json.dumps(record), source.url + "/other")
    assert not portal_license.detect(source.page_url, json.dumps(record | {"id": "b" * 32}), source.url)
    assert not portal_license.detect(source.page_url, json.dumps(record | {"license": "CC0"}), source.url)
    assert not portal_license.detect(source.page_url, json.dumps(record | {"licenseInfo": ""}), source.url)
    assert not portal_license.detect(source.page_url, "<body>CC BY 4.0</body>", source.url)
