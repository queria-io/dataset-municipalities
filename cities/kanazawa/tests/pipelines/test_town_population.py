"""金沢市「町丁別人口・世帯数」「町丁別・5歳ごと人口・世帯数」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2026, 1, 1)


def _town(*rows) -> list[list[str]]:
    return [["町丁名", "秘匿地域(x)、合算地域", "統計区", "世帯数", "人口（男）", "人口（女）"], *map(list, rows)]


def test_parse_town_keeps_suppressed_rows_and_drops_placeholders():
    towns = tp.parse_town(
        _town(
            ["広坂１丁目　　", "", "01統計区", "33", "27", "32"],
            ["枝町", "新竪町３丁目に合算", "01統計区", "X", "X", "X"],
            ["0", "", "30統計区", "0", "0", "0"],
        ),
        "x",
    )
    assert towns == [("広坂1丁目", [33, 27, 32]), ("枝町", [None, None, None])]
    rows = tp.population_rows(towns, AS_OF, "u")
    assert [(r["row_order"], r["street_address"], r["population_total"]) for r in rows] == [
        (1, "広坂1丁目", "59"),
        (2, "枝町", ""),
    ]


def test_parse_town_drops_variation_selectors():
    towns = tp.parse_town(_town(["味噌\U000e0100屋町", "", "01統計区", "1", "1", "1"]), "x")
    assert towns[0][0] == "味噌屋町"


@pytest.mark.parametrize("values", [["1", "X", "2"], ["1", "", "2"], ["1", "-", "2"]])
def test_parse_town_rejects_unreadable_values(values):
    with pytest.raises(ValueError):
        tp.parse_town(_town(["町", "", "01統計区", *values]), "x")


def test_check_city_compares_only_the_latest_point():
    towns = [("a", [1, 2, 3]), ("b", [None, None, None])]
    past = date(2025, 1, 1)
    tp.check_city(towns, {AS_OF: (1, 2, 3)}, AS_OF, latest=AS_OF)
    with pytest.raises(ValueError, match="合いません"):
        tp.check_city(towns, {AS_OF: (1, 2, 4)}, AS_OF, latest=AS_OF)
    with pytest.raises(ValueError, match="全市の値がありません"):
        tp.check_city(towns, {past: (1, 2, 3)}, AS_OF, latest=AS_OF)
    tp.check_city(towns, {past: (9, 9, 9)}, past, latest=AS_OF)
    tp.check_city(towns, {}, past, latest=AS_OF)


def _age(*lines, survey="2025/12/31") -> list[list[str]]:
    header = ["調査年月日", "地域名", "総人口", "男性", "女性"]
    header += [label + sex for label in tp._AGE_LABELS for sex in ("男性", "女性")]
    return [header, *[[survey, name, *values] for name, *values in lines]]


def test_parse_age_builds_totals_by_band():
    ages = tp.parse_age(_age(["町", "36", "18", "18", *["1"] * 36]), AS_OF, "x")
    rows = tp.age_rows(ages, AS_OF, "u")
    assert len(rows) == 19
    assert (rows[0]["age_group"], rows[0]["population_total"]) == ("総数", "36")
    assert (rows[-1]["age_group"], rows[-1]["age_from"], rows[-1]["age_to"]) == ("85歳以上", "85", "")
    assert rows[-1]["population_total"] == "2"


def test_parse_age_allows_suppressed_bands_with_total():
    ages = tp.parse_age(_age(["町", "4", "0", "4", *["X"] * 36]), AS_OF, "x")
    assert ages[0][1][:2] == [(4, 0, 4), (None, None, None)]


@pytest.mark.parametrize(
    "line",
    [
        ["町", "37", "18", "18", *["1"] * 36],
        ["町", "36", "18", "18", "2", *["1"] * 35],
        ["町", "36", "18", "18", "X", *["1"] * 35],
    ],
)
def test_parse_age_rejects_wrong_sums(line):
    with pytest.raises(ValueError):
        tp.parse_age(_age(line), AS_OF, "x")


def test_parse_age_rejects_another_date():
    with pytest.raises(ValueError, match="調査年月日"):
        tp.parse_age(_age(["町", "36", "18", "18", *["1"] * 36], survey="2025-11-30"), AS_OF, "x")


def test_check_match_stops_outside_known_differences():
    towns = [("高池町", [4, 2, 4])]
    ages = [("高池町", [(None, None, None)])]
    tp.check_match(towns, ages, date(2013, 1, 1))
    with pytest.raises(ValueError, match="合いません"):
        tp.check_match(towns, ages, AS_OF)


def test_parse_city_sums_ages():
    rows = [["年月日", "世帯数", "0歳（男）", "0歳（女）", "1歳（男）", "1歳（女）"], ["R8.1.1現在", "3", "1", "2", "3", "4"]]
    assert tp.parse_city(rows) == {AS_OF: (3, 4, 6)}


def test_listing_rejects_another_license():
    package = {
        "name": tp.AGE_DATASET,
        "license_id": "other",
        "resources": [{"name": "金沢市_町丁別・年齢5歳階級別人口（2026年1月）.csv", "url": "u", "id": "i"}],
    }
    with pytest.raises(RuntimeError, match="CC BY"):
        tp.listing([package])
