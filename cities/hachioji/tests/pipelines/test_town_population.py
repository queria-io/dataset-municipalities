"""八王子市「町丁別世帯数及び人口」「町丁別年齢別人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2025, 12, 31)


# 人口関連オープンデータ一覧のページから、検査に使う部分を切り出したもの
_CATALOG = """<table><tbody>
<tr><td><a href="/hachiouji/jinko/005/index.html">町丁別年齢別人口（エクセル）</a></td></tr>
<tr><td><a href="/hachiouji/jinko/004/index.html">町丁別世帯数及び人口（エクセル）</a></td></tr>
</tbody></table>
<h2>ライセンス表示について</h2>
<p>オープンデータカタログページ（以下、「カタログページ」と言います。）で提供するデータは、クリエイティブ・コモンズ・ライセンス「CC BY」を採用しています。</p>
<p>「データのタイトル」、八王子市、CC BY 4.0</p>
"""


def test_check_license_accepts_the_catalog_page():
    tp.check_license(_CATALOG)


@pytest.mark.parametrize(
    "removed,message",
    [
        ("クリエイティブ・コモンズ・ライセンス「CC BY」を採用しています。", "ライセンス"),
        ("八王子市、CC BY 4.0", "ライセンス"),
        ('href="/hachiouji/jinko/004/index.html"', "一覧へのリンク"),
        ('href="/hachiouji/jinko/005/index.html"', "一覧へのリンク"),
    ],
)
def test_check_license_rejects_a_missing_part(removed, message):
    assert removed in _CATALOG
    with pytest.raises(RuntimeError, match=message):
        tp.check_license(_CATALOG.replace(removed, ""))


def test_listing_takes_the_year_from_the_link_or_the_fiscal_year_of_the_page():
    page = (
        "<title>平成23年度町丁別世帯数及び人口（エクセル）</title>"
        '<a href="./a.xls">4月末日現在（エクセル形式）</a><a href="./b.xls">3月末日現在</a>'
        '<a href="./c.xlsx">令和7年12月末日現在</a><a href="./c.xlsx"> </a><a href="./d.pdf">5月末日現在</a>'
    )
    found = tp.listing(page, "https://example.test/p/x.html")
    assert found == {
        date(2011, 4, 30): "https://example.test/p/a.xls",
        date(2012, 3, 31): "https://example.test/p/b.xls",
        date(2025, 12, 31): "https://example.test/p/c.xlsx",
    }


def test_listing_rejects_two_files_for_one_date():
    page = '<a href="a.xls">令和7年12月末日現在</a><a href="b.xls">令和7年12月末日現在</a>'
    with pytest.raises(ValueError, match="複数"):
        tp.listing(page, "https://example.test/x.html")


def test_select_points_takes_the_nearest_to_january_and_the_latest():
    points = [date(2011, 4, 30), date(2011, 11, 30), date(2011, 12, 31), date(2012, 6, 30)]
    assert tp._select_points(points) == [date(2011, 4, 30), date(2011, 12, 31), date(2012, 6, 30)]


@pytest.mark.parametrize("value", ["絹ｹ丘1丁目", "絹ケ丘１丁目", "絹ヶ丘1丁目"])
def test_name_unifies_spellings(value):
    assert tp._name(value) == "絹ヶ丘1丁目"


def test_name_removes_variation_selectors():
    assert tp._name("大塚\U000e0104") == "大塚"


def _town_rows(label="令和7年12月末日現在", total=(3, 3, 4, 7)) -> list[list]:
    return [
        ["町丁別世帯数及び人口報告表", "", "", "", ""],
        ["", "", "", label, ""],
        ["地域", "世帯数\n（日本人＋外国人の合計）", "人口", "", ""],
        ["", "", "男", "女", "総数"],
        ["総　数", *total],
        ["横山町", 1, 1, 2, 3],
        ["千人町１丁目", 2, 2, 2, 4],
        ["", "", "", "", ""],
    ]


def test_parse_town_reorders_the_columns():
    entries = tp.parse_town(_town_rows(), AS_OF, "x")
    assert entries == [("", [3, 7, 3, 4]), ("横山町", [1, 3, 1, 2]), ("千人町1丁目", [2, 4, 2, 2])]
    rows = tp.population_rows(entries, AS_OF, "u")
    assert [(r["row_order"], r["row_type"], r["street_address"]) for r in rows] == [
        (1, "市", ""),
        (2, "町丁", "横山町"),
        (3, "町丁", "千人町1丁目"),
    ]


def test_parse_town_rejects_another_date():
    with pytest.raises(ValueError, match="日付"):
        tp.parse_town(_town_rows("令和6年12月末日現在"), AS_OF, "x")


def test_parse_town_rejects_a_wrong_total():
    with pytest.raises(ValueError, match="合いません"):
        tp.parse_town(_town_rows(total=(3, 3, 5, 8)), AS_OF, "x")


def _age_values(young: int, old: int) -> list[int]:
    """総数、年齢 3 区分、0～4歳から 100歳以上の 21 階級。0～4歳と 100歳以上にだけ人がいる。"""
    return [young + old, young, 0, old, young] + [0] * 19 + [old]


def _age_rows(town_female=(1, 0)) -> list[list]:
    header = ["", "", *tp._AGE_HEADER]
    total, male = _age_values(2, 1), _age_values(1, 1)
    female = [t - m for t, m in zip(total, male)]
    rows = [["", "", "令和7年12月末日現在"], header]
    for name, kind in ((tp.CITY_NAME, "総数"), ("横山町", "合計")):
        rows.append([name, kind, *total])
        rows.append(["", "男", *male])
        rows.append(["", "女", *(female if kind == "総数" else _age_values(*town_female))])
    return rows


def test_parse_age_and_age_rows():
    entries = tp.parse_age(_age_rows(), AS_OF, "x")
    rows = tp.age_rows(entries, AS_OF, "a")
    assert len(rows) == 2 * 22
    assert [(r["age_group"], r["age_from"], r["age_to"], r["population_total"]) for r in rows[:2]] == [
        ("総数", "", "", "3"),
        ("0～4歳", "0", "4", "2"),
    ]
    assert (rows[21]["age_group"], rows[21]["age_to"], rows[21]["population_male"]) == ("100歳以上", "", "1")


def test_parse_age_rejects_a_wrong_sex_sum():
    with pytest.raises(ValueError, match="男女の和"):
        tp.parse_age(_age_rows(town_female=(2, 0)), AS_OF, "x")


def test_sheet_month_reads_excel_serials():
    assert tp._sheet_month(40603.0) == (2011, 3)


def test_check_match_compares_shared_dates_only():
    population = tp.population_rows([("", [1, 3, 2, 1]), ("横山町", [1, 3, 2, 1])], AS_OF, "u")
    by_age = tp.age_rows(tp.parse_age(_age_rows(), AS_OF, "x"), AS_OF, "a")
    tp.check_match(population, by_age)
    with pytest.raises(ValueError, match="合いません"):
        tp.check_match(population[:1], by_age)
    tp.check_match(population[:1], tp.age_rows(tp.parse_age(_age_rows(), AS_OF, "x"), date(2026, 9, 30), "a"))
