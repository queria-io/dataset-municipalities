"""町丁別の世帯数と人口（第5表）の取得処理のテスト。"""

from pipelines.town_population import _parse, _table5_csv_url, _year_pages

_CSV_1995 = """地域コード,地域,町丁別地域階層,地域,世帯数,人口／総数,人口／男,人口／女
13101,千代田区,0,千代田区総数,18474,41118,19661,21457
13101,千代田区,1,丸の内一丁目,1,1,1,-
,,,,,,,
区市町村、町丁別の世帯数及び男女別人口,,,,,,,
"""

_CSV_2021 = """\ufeff地域コード,地域,町丁別地域階層,町丁別地域,世帯数(世帯),人口／総数(人),人口／男(人),人口／女(人)
13101,千代田区,0,千代田区総数,37787,67216,33698,33518
13101,千代田区,1,丸の内三丁目,-,-,-,-
,,,,,,,
町丁別地域階層（0:区市町村総数　1:町丁）,,,,,,,
"""


def test_parse_maps_columns_by_position_across_header_variants():
    url = "https://example.test/jy21qv0500.csv"
    old = _parse(_CSV_1995, 1995, "https://example.test/TOB5O7A0v.csv")
    new = _parse(_CSV_2021, 2021, url)

    # 注記行は落ち、町丁の列の見出しが「地域」の年も同じキーになる
    assert [r["street_address"] for r in old] == ["千代田区総数", "丸の内一丁目"]
    assert new[1] == {
        "year": "2021",
        "row_order": 2,
        "city_code": "13101",
        "city_and_county": "千代田区",
        "area_level": "1",
        "street_address": "丸の内三丁目",
        "household_total": "-",
        "population_total": "-",
        "population_male": "-",
        "population_female": "-",
        "source_url": url,
    }


def test_parse_rejects_unknown_header():
    try:
        _parse("地域階層,地域コード,地域,世帯数,総数,男,女,密度\n", 2005, "x")
    except ValueError:
        return
    raise AssertionError("ヘッダーの並びが違う表を受け付けた")


def test_year_pages_and_table5_link_in_year_page():
    index = '<a href="/juukiy/1995/TOB5P400.htm">平成7年</a><a href="/juukiy/2026/jy26000001.htm">令和8年</a>'
    assert _year_pages(index) == {
        1995: "https://www.toukei.metro.tokyo.lg.jp/juukiy/1995/TOB5P400.htm",
        2026: "https://www.toukei.metro.tokyo.lg.jp/juukiy/2026/jy26000001.htm",
    }

    # 本文の注記にも「第5表」が出るが、表番号だけのセルの後ろのリンクを取る
    year_html = (
        "<p>※ 第5表の港区の町丁別データについて訂正しました。"
        '<a href="/juukiy/1995/TOB5O6A0v.csv">CSV</a></p>'
        "<tr><td>第5表</td><td>区市町村、町丁別の世帯数及び男女別人口</td>"
        '<td><a href="/juukiy/1995/TOB5O7A0v.csv">CSV</a></td></tr>'
    )
    assert (
        _table5_csv_url("https://www.toukei.metro.tokyo.lg.jp/juukiy/1995/TOB5P400.htm", year_html)
        == "https://www.toukei.metro.tokyo.lg.jp/juukiy/1995/TOB5O7A0v.csv"
    )


def test_table5_link_to_list_page_takes_first_csv(monkeypatch):
    # 2001年分以降は第5表のセルの後ろが一覧ページで、その先頭の CSV が全都の表
    import pipelines.town_population as m

    list_html = (
        '<a href="/juukiy/2021/jy21qv0500.csv">CSV</a>'
        '<a href="/juukiy/2021/jy21qa0501.xls">千代田区</a>'
    )
    monkeypatch.setattr(m, "_get", lambda url: list_html.encode("utf-8"))
    year_html = '<tr><td>第5表</td><td><a href="/juukiy/2021/jy21q10501.htm">一覧へ</a></td></tr>'
    assert (
        m._table5_csv_url("https://www.toukei.metro.tokyo.lg.jp/juukiy/2021/jy21000001.htm", year_html)
        == "https://www.toukei.metro.tokyo.lg.jp/juukiy/2021/jy21qv0500.csv"
    )
