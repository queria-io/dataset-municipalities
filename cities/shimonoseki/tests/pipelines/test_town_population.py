"""下関市の町丁別の人口の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2020, 12, 31)


def _band_values(total: int) -> list[int]:
    """0～4歳から 100歳以上までの 21 個と総数。全員を 0～4歳にする。"""
    return [total] + [0] * 20 + [total]


def _age_rows(towns: dict[str, tuple[int, int]], label="令和2年12月31日現在") -> list[list]:
    rows = [["5歳階層年齢別男女別人口（町名別）"] + [""] * 23 + [label], [""] * 25, list(tp._AGE_HEADER)]
    for name, (male, female) in towns.items():
        for sex, value in (("総数　", male + female), ("男　", male), ("女　", female)):
            first = sex.startswith("総数")
            rows.append(["本庁" if first else "", name if first else "", sex, *_band_values(value)])
    return rows


def _city(male: int, female: int) -> list[list[int]]:
    return [_band_values(male + female), _band_values(male), _band_values(female)]


def _household_rows(towns: list[tuple], district: tuple, city: tuple) -> list[list]:
    return [
        ["", "町名別の男女別人口・世帯数", "", "", "令和２年１２月３１日現在", ""],
        [""] * 6,
        ["地区別", "町名", "人口（総数）", "人口（男）", "人口（女）", "世帯数"],
        *[["本庁", *town] for town in towns],
        ["", "本庁計", *district],
        ["", "下関市総計", *city],
    ]


def test_households_only_for_towns_with_the_same_population():
    age = tp.parse_age(_age_rows({"千鳥ヶ丘町": (2, 3), "合わせた町": (4, 4), "空の町": (0, 0)}), AS_OF, "x")
    households = tp.parse_households(
        _household_rows(
            [("千鳥ケ丘町", 5, 2, 3, 4), ("合わせた町", 7, 4, 3, 3), ("別の町", 1, "  ", 1, 1), ("空の町", "", "", "", "")],
            (13, 6, 7, 8),
            (13, 6, 7, 8),
        ),
        AS_OF,
        "x",
    )
    population, by_age = tp.build_rows(AS_OF, age, _city(6, 7), households, "age", "city")
    assert [(r["row_type"], r["street_address"], r["household_total"]) for r in population] == [
        ("市", "", "8"),
        ("町丁", "千鳥ヶ丘町", "4"),
        ("町丁", "合わせた町", ""),
        ("町丁", "空の町", "0"),
    ]
    assert len(by_age) == len(population) * 22
    assert [(r["age_group"], r["population_total"]) for r in by_age[:2]] == [("総数", "13"), ("0～4歳", "13")]


def test_towns_must_add_up_to_the_city_table():
    age = tp.parse_age(_age_rows({"町": (2, 3)}), AS_OF, "x")
    with pytest.raises(ValueError, match="合いません"):
        tp.build_rows(AS_OF, age, _city(2, 4), None, "age", "city")


def test_parse_age_rejects_another_date():
    with pytest.raises(ValueError, match="日付"):
        tp.parse_age(_age_rows({"町": (1, 1)}, "令和2年11月30日現在"), AS_OF, "x")


def test_parse_households_checks_the_district_total():
    rows = _household_rows([("町", 5, 2, 3, 4)], (6, 3, 3, 4), (6, 3, 3, 4))
    with pytest.raises(ValueError, match="地区の計"):
        tp.parse_households(rows, AS_OF, "x")


def test_listing_reads_single_months_and_whole_years():
    page = (
        '<div id="main_body"><p>町名別</p>'
        '<a href="/uploaded/attachment/1.xls">令和 8年 1月末 [Excel]</a>'
        '<a href="/uploaded/attachment/2.xls">平成31年 1月末～令和元年12月末[Excel]</a>'
        '<p>全市及び地区別（前月末）</p><a href="/uploaded/attachment/3.xls">令和 8年 1月末</a></div>'
    )
    files = tp.section_listing(page, tp.HOUSEHOLD_PAGE, "町名別", "全市及び地区別")
    assert len(files) == 13
    assert files[date(2019, 12, 31)]["url"].endswith("/2.xls")
    assert files[date(2026, 1, 31)]["url"].endswith("/1.xls")


def test_license_needs_a_cc_by_registration_of_the_page():
    package = {"result": {"license_id": "cc-by", "resources": [{"url": tp.AGE_PAGE}]}}
    tp.check_license(package, tp.AGE_PAGE)
    with pytest.raises(RuntimeError):
        tp.check_license(package, tp.CITY_PAGE)
