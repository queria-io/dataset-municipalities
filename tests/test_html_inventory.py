from datetime import date

import pytest

from municipalities import site
from scripts import build_city


def inventory(monkeypatch, links, notice=None):
    item = next(i for i in build_city.load_items() if i["id"] == "open_data_list")
    entry = next(s for s in item["sources"] if s["lg_code"] == "012262")
    page = f'<p>{notice or entry["license_notice"]}<br><span>{entry["inventory_heading"]}</span><br>{links}</p>'
    monkeypatch.setattr(site, "get", lambda url, **kwargs: (url, page))
    return build_city.judge_item({"lg_code": "012262"}, item, date.today())


def test_html_inventory_keeps_distinct_files_and_missing_ids(monkeypatch):
    links = ('<a href="files/a.zip">避難場所<span>(1KB)</span></a>地震<br />'
             '<a href="files/b.zip">避難場所</a>洪水')
    source, result = inventory(monkeypatch, links)
    assert source.format == "HTML" and source.license == "CC-BY-4.0"
    assert [row["ファイル_説明"] for row in result.rows] == ["地震", "洪水"]
    assert all(row["データセット_タイトル"] == "避難場所" and row["全国地方公共団体コード"] == "012262"
               and not row["データセット_ID"] and not row["ファイル_ID"] for row in result.rows)
    assert len({row["national_key"] for row in result.rows}) == 2
    assert any(i.label == "other_format" for i in result.issues)


@pytest.mark.parametrize("links,notice", [
    ('<a href="a.zip">A</a>', "利用条件変更"),
    ('<a href="https://example.org/list.csv">A</a>', None),
    ('<a href="login.html">ログイン</a>', None),
    ("", None),
])
def test_inventory_does_not_accept_an_unverified_page(monkeypatch, links, notice):
    with pytest.raises(ValueError):
        inventory(monkeypatch, links, notice)


def test_harp_pagination_and_file_specific_terms(monkeypatch):
    from municipalities import catalog, html_inventory

    base = "https://www.harp.lg.jp/opendata/"
    search = base + "dataset/search/?s%5Barea_id%5D=47"
    next_page = search.replace("/search/?", "/search/index.p2.html?")
    page = base + "dataset/20.html"
    title = "資料【恵庭市】"
    pages = {
        base + "terms.html": "サービス提供団体が著作権を有する 表示4.0国際",
        search: f'<a href="{base}dataset/1.html">資料【他市】</a><a href="{next_page}">次のページ</a>',
        next_page: f'<a href="{page}">{title}</a>',
        page: f'<h1 class="name">{title}</h1><dt>更新日時</dt><dd>2026年2月1日</dd>'
              '<div class="resource"><dt>更新日時</dt><dd class="info-list__content">2026年1月1日</dd>'
              '<div class="icons"><span class="license"><img alt="CC BY-ND"></span>'
              '<a class="download" href="20/resource/42/a.csv">ダウンロード</a></div></div>',
    }
    monkeypatch.setattr(site, "get", lambda url, **kwargs: (url, pages[url]))
    monkeypatch.setattr(catalog, "harp_html", lambda url: (url, pages[url]))
    item = next(i for i in build_city.load_items() if i["id"] == "open_data_list")
    entry = next(s for s in item["sources"] if s["lg_code"] == "012319")
    source = build_city.listed_source(entry)
    row, = html_inventory.harp_inventory(item, entry, source).rows
    assert row["データセット_ID"] == "20" and row["ファイル_ID"] == "42"
    assert row["ファイル_ライセンス"] == "CC-BY-ND"
    assert row["ファイル_最終更新日"] == "2026-01-01"
    pages[search] = pages[search].replace(next_page, "https://elsewhere.jp")
    with pytest.raises(ValueError):
        html_inventory.harp_inventory(item, entry, source)
