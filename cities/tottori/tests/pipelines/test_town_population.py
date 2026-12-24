"""鳥取市「町別世帯数・人口」「町別世帯数、年齢(5歳階級)別人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2024, 12, 31)


def _town_rows(area=(3, 7, 3, 4), city=(3, 7, 3, 4)) -> list[list]:
    return [
        ["町別世帯数、人口", "", "", "", ""],
        ["（令和6年12月31日現在の住民登録）", "", "", "", "空欄は0"],
        ["町　　　名", "世帯数", "人　　口", "", ""],
        ["", "", "計", "男", "女"],
        ["尚徳町", "      ", "      ", "      ", "      "],
        ["東町一丁目", 1, 3, 1, 2],
        ["久松地区計", 1, 3, 1, 2],
        ["南町", 2, 4, 2, 2],
        ["国英地区", 2, 4, 2, 2],
        ["旧鳥取市計", *area],
        ["鳥取市計", *city],
    ]


def test_parse_town_reads_areas_and_blank_cells():
    tree = tp.parse_town(_town_rows(), AS_OF, "x")
    rows = tp.population_rows(tree, AS_OF, "u", "x")
    assert [(r["row_type"], r["street_address"], r["population_total"]) for r in rows] == [
        ("市", "", "7"),
        ("地域", "旧鳥取市", "7"),
        ("町丁", "尚徳町", "0"),
        ("町丁", "東町一丁目", "3"),
        ("町丁", "南町", "4"),
    ]


@pytest.mark.parametrize("area,city", [((3, 8, 3, 4), (3, 7, 3, 4)), ((3, 7, 3, 4), (3, 8, 3, 4))])
def test_parse_town_rejects_wrong_sums(area, city):
    with pytest.raises(ValueError, match="合いません"):
        tp.parse_town(_town_rows(area, city), AS_OF, "x")


def test_town_listing_reads_yearly_quarterly_and_monthly_files():
    page = (
        '<a href="/uploaded/attachment/2.xlsx">令和8年11月 [Excelファイル／33KB]</a>'
        '<a href="/uploaded/attachment/1.xlsx">平成31年1月～令和元年12月 [Excelファイル／264KB]</a>'
        '<a href="/uploaded/attachment/3.xlsx">平成12年3月・9月・12月 [Excelファイル／50KB]</a>'
    )
    files = tp.town_listing(page)
    assert len(files) == 16
    assert files[date(2026, 11, 30)]["monthly"]
    assert files[date(2019, 12, 31)]["url"].endswith("/1.xlsx")
    assert date(2000, 9, 30) in files


LABELS = ["", "町名", "世帯数", "女"] + [f"{low}～{low + 4}" for low in range(0, 105, 5)] + ["0～14", "15～64", "65～"]


def _block(name: str, male: int | str, female: int, note: str = "") -> list[list]:
    """1 町 3 行。すべての人を 0～4歳に置く。"""

    def line(label: str, total: int) -> list:
        return ["", label, "", total, total] + [0] * 20 + [total, 0, 0]

    if male == "秘匿":
        return [
            ["", name, 1, "秘匿", "秘匿"] + [""] * 20 + [1, 0, 0],
            ["", note, "", ""] + [""] * 21 + [female, 0, 0],
            ["", "", "", ""] + [""] * 21 + [1 + female, 0, 0],
        ]
    return [line(name, male), line(note, female), line("", male + female)]


def test_parse_age_keeps_suppressed_towns_without_bands():
    rows = [LABELS, *_block("馬場町", 2, 3), *_block("港町", "秘匿", 2), *_block("鳥取市計", 3, 5)]
    trees = tp.parse_age(rows, AS_OF, "x")
    towns = dict(trees["総数"][1][0][2])
    assert towns["港町"][:2] == [3, None]
    assert towns["馬場町"][:2] == [5, 5]


def test_parse_age_drops_member_of_merged_row():
    rows = [
        LABELS,
        *_block("福部町久志羅・中", 3, 4, "（合算）"),
        *_block("福部町中", "秘匿", 1, "（福部町久志羅と合算）"),
        *_block("鳥取市計", 3, 4),
    ]
    trees = tp.parse_age(rows, AS_OF, "x")
    assert [name for name, _ in trees["総数"][1][0][2]] == ["福部町久志羅・中"]
    assert tp.merged_members("福部町久志羅・中") == ["福部町久志羅", "福部町中"]


def test_select_points_takes_nearest_to_january_and_latest():
    points = [date(2015, 12, 31), date(2016, 1, 31), date(2016, 6, 30), date(2016, 11, 30)]
    assert tp._select_points(points) == [date(2015, 12, 31), date(2016, 11, 30)]


def test_parse_age_reads_first_of_two_city_totals_as_former_city():
    rows = [
        LABELS,
        *_block("馬場町", 2, 3),
        *_block("鳥取市計", 2, 3),
        *_block("国府町雨滝", 1, 1),
        *_block("旧国府町計", 1, 1),
        *_block("鳥取市計", 3, 4),
    ]
    city, areas = tp.parse_age(rows, AS_OF, "x")["総数"]
    assert city[0] == 7
    assert [(name, values[0]) for name, values, _ in areas] == [("旧鳥取市", 5), ("国府町", 2)]
