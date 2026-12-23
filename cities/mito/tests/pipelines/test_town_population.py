"""水戸市の町丁別の世帯数・人口と年齢別人口の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

URL = "https://example.test/uploaded/attachment/1.xlsx"
TOP = 101


def _ages(**values) -> list[int]:
    ages = [0] * (TOP + 1)
    for key, value in values.items():
        ages[int(key[1:])] = value
    return ages


def _block(name: str, male: list[int], female: list[int]) -> list[list]:
    total = [m + f for m, f in zip(male, female)]
    return [
        [label, sex, sum(a), sum(a[:15]), sum(a[15:65]), sum(a[65:]), *a]
        for label, sex, a in ((name, "男", male), ("", "女", female), ("", "計", total))
    ]


def _rows(towns=None, title="水戸市　町丁別年齢別住民基本台帳人口（令和８年１月１日現在）") -> list[list]:
    towns = towns or [("青柳町", _ages(a0=1, a100=2), _ages(a20=3)), ("赤塚１丁目", _ages(a101=4), _ages(a99="5"))]
    towns = [(name, [int(v) for v in male], [int(v) for v in female]) for name, male, female in towns]
    city = [[sum(c) for c in zip(*(town[i] for town in towns))] for i in (1, 2)]
    header = ["", "年齢", "総数", "0～14", "15～64", "65～", *map(float, range(TOP)), f"{TOP}-"]
    rows = [[title], header, ["町名"], *_block("総数", *city)]
    for town in towns:
        rows += _block(*town)
    return [*rows, ["", ""]]


def _parse(rows):
    return tp.parse_rows(date(2026, 1, 1), rows, URL)


def test_rows_and_top_age():
    towns = _parse(_rows())
    assert [t["name"] for t in towns] == ["総数", "青柳町", "赤塚1丁目"]
    population, ages = tp.build(date(2026, 1, 1), URL, towns, (9, 15, 7, 8))
    assert [(r["row_type"], r["street_address"], r["household_total"], r["population_total"]) for r in population] == [
        ("市", "", "9", "15"),
        ("町丁", "青柳町", "", "6"),
        ("町丁", "赤塚1丁目", "", "9"),
    ]
    assert len(ages) == 3 * 102 and population[0]["city_code"] == "08201"
    top = ages[101]
    assert (top["age_group"], top["age_from"], top["age_to"], top["population_total"]) == ("100歳以上", "100", "", "6")
    assert ages[0]["age_group"] == "総数" and ages[0]["age_from"] == ""


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r[0].__setitem__(0, "水戸市　町丁別年齢別住民基本台帳人口（令和７年１月１日現在）"),
        lambda r: r[1].__setitem__(8, 3.0),
        lambda r: r[3].__setitem__(2, r[3][2] + 1),
        lambda r: r[5].__setitem__(6, r[5][6] + 1),
        lambda r: r[6].__setitem__(6, ""),
        lambda r: r[6].__setitem__(0, "総数"),
        lambda r: r.__delitem__(slice(6, 9)),
        lambda r: r[9].__setitem__(0, "青柳町"),
        lambda r: r[7].__setitem__(1, "男"),
        lambda r: r.__delitem__(8),
    ],
)
def test_rows_reject(change):
    rows = _rows()
    change(rows)
    with pytest.raises(ValueError):
        _parse(rows)


def test_city_table_is_required_and_matches():
    towns = _parse(_rows())
    for city in (None, (9, 16, 7, 9)):
        with pytest.raises(ValueError):
            tp.build(date(2026, 1, 1), URL, towns, city)


def test_city_table():
    html = (
        "<table><tr><th>区分</th><th>世帯数</th><th>総数</th><th>男</th><th>女</th></tr>"
        "<tr><td>令和元年10月1日</td><td>126,160世帯</td><td>271,810人</td><td>133,065人</td><td>138,745人</td></tr></table>"
    )
    assert tp.city_table(html) == {date(2019, 10, 1): (126160, 271810, 133065, 138745)}
    with pytest.raises(ValueError):
        tp.city_table(html.replace("126,160世帯", "-"))


def _data_page(*links) -> str:
    anchors = "".join(f'<a href="{href}">{label}</a>' for href, label in links)
    return f"<p>住民基本台帳人口（外国人を含む）を掲載しています。</p>{anchors}"


def test_listing():
    page = _data_page(
        ("/a/1.xlsx", "町丁別年齢別人口（平成31年4月1日現在）[Excelファイル／416KB]"),
        ("/a/2.xlsx", "学区（小学校）別年齢別人口（令和元年7月1日現在）"),
        ("/a/3.xls", "町丁別年齢別人口（令和元年7月1日現在） [Excelファイル]"),
    )
    assert tp.listing(page) == {date(2019, 4, 1): tp.SITE + "/a/1.xlsx", date(2019, 7, 1): tp.SITE + "/a/3.xls"}
    for bad in (
        _data_page(("/a/1.xlsx", "町丁別年齢別人口（最新）")),
        _data_page(),
        page.replace("外国人を含む", ""),
    ):
        with pytest.raises(RuntimeError):
            tp.listing(bad)


def test_license_checks():
    about = (
        "<p>このライブラリに掲載している内容につきましては、クリエイティブコモンズ表示2.1日本ライセンス</p>"
        f'<a href="{tp.LICENSE_URL}">CC</a><a href="/uploaded/attachment/10206.pdf">水戸市オープンデータ利用規約（平成27年1月）</a>'
    )
    assert tp.terms_url(about) == tp.SITE + "/uploaded/attachment/10206.pdf"
    for bad in (about.replace("2.1日本", "非営利"), about.replace(tp.LICENSE_URL, "#"), about.replace(".pdf", ".html")):
        with pytest.raises(RuntimeError):
            tp.terms_url(bad)
    tp.check_terms("http://creativecommons.org/licenses/by/2.1/jp/legalcode", "u")
    with pytest.raises(RuntimeError):
        tp.check_terms("http://creativecommons.org/licenses/by-nc/2.1/jp/legalcode", "u")
    tp.check_library("<title>水戸市オープンデータライブラリ - 水戸市ホームページ</title>")
    with pytest.raises(RuntimeError):
        tp.check_library("<title>水戸市</title>")
    tp.check_category('<a href="/site/open-data/3574.html">住民基本台帳人口</a>')
    with pytest.raises(RuntimeError):
        tp.check_category("")


def test_select_points():
    points = [date(2015, 10, 1), date(2016, 4, 1), date(2016, 10, 1), date(2017, 4, 1), date(2017, 7, 1)]
    assert tp.select_points(points) == [date(2016, 4, 1), date(2017, 4, 1), date(2017, 7, 1)]


def test_latest_point_that_fails_is_skipped():
    files = {date(2025, 1, 1): "a", date(2026, 1, 1): "b", date(2026, 7, 1): "c", date(2026, 10, 1): "d"}

    def read(bad):
        def inner(as_of, url):
            if url in bad:
                raise ValueError(url)
            return [url], [url]

        return inner

    assert [p[1] for p in tp.read_points(files, read(""))] == ["a", "b", "d"]
    assert [p[1] for p in tp.read_points(files, read("d"))] == ["a", "b", "c"]
    for bad in ("cd", "a"):
        with pytest.raises(ValueError):
            tp.read_points(files, read(bad))
