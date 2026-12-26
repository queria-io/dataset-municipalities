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


def test_harp_inventory_reads_the_api_and_the_terms_of_each_file(monkeypatch):
    from municipalities import catalog, html_inventory

    base = "https://www.harp.lg.jp/opendata"

    def dataset(number, publisher, **resource):
        return {
            "id": number, "name": f"資料【{publisher}】", "url": f"{base}/dataset/{number}.html",
            "updated": "2026-02-01T10:00:00+09:00", "groups": [{"name": f"北海道オープンデータポータルサイト/{publisher}"}],
            "resources": [{
                "name": "a.csv", "format": "CSV", "updated": "2026-01-01T10:00:00+09:00",
                "url": f"{base}/fs/1/2/a.csv", "download_url": f"{base}/dataset/{number}/resource/42/a.csv",
                "license": {"name": "表示－改変禁止（CC BY-ND）"}, **resource,
            }],
        }

    rows = [dataset(20, "恵庭市"), dataset(1, "他市"), dataset(2, "北海道")]
    terms = "サービス提供団体が著作権を有する 表示4.0国際"
    monkeypatch.setattr(site, "get", lambda url, **kwargs: (url, terms))
    monkeypatch.setattr(catalog, "_get", lambda url: {"result": {"count": len(rows), "results": rows}})
    item = next(i for i in build_city.load_items() if i["id"] == "open_data_list")
    entry = next(s for s in item["sources"] if s["lg_code"] == "012319")
    catalog._harp.cache_clear()
    try:
        row, = html_inventory.harp_inventory(item, entry).rows
        assert row["データセット_ID"] == "20" and row["ファイル_ID"] == "42"
        assert row["ファイル_ライセンス"] == "CC-BY-ND"
        assert row["ファイル_最終更新日"] == "2026-01-01"
        assert row["ファイル_ダウンロードURL"] == f"{base}/dataset/20/resource/42/a.csv"
        rows[0] = dataset(20, "恵庭市", download_url="https://elsewhere.jp/a.csv")
        catalog._harp.cache_clear()
        with pytest.raises(ValueError):
            html_inventory.harp_inventory(item, entry)
    finally:
        catalog._harp.cache_clear()
