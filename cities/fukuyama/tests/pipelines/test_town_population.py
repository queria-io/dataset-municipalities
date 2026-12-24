"""福山市「町別人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2021, 3, 31)


def _line(name: str, households: int, male: list[int], female: list[int]) -> list:
    return [name, households, sum(male) + sum(female), sum(male), sum(female), *male, *female]


def _bands(first: int, last: int = 0) -> list[int]:
    return [first] + [0] * 21 + [last]


def _csv(rows: list[list], header=None) -> bytes:
    lines = [header or tp._SEX_HEADER, *rows]
    return "".join(",".join(map(str, row)) + "\r\n" for row in lines).encode("utf-8-sig")


def _rows(city=None) -> list[list]:
    return [
        city or _line("合計", 3, _bands(2, 1), _bands(4)),
        _line("住居表示未決定分", 0, _bands(0), _bands(0)),
        _line("青葉台一丁目", 1, _bands(2), _bands(1)),
        _line("神辺町旭丘・大字八尋", 2, _bands(0, 1), _bands(3)),
    ]


def test_parse_point():
    population, by_age = tp.parse_point(AS_OF, _csv(_rows()), "u")
    assert [(r["row_order"], r["row_type"], r["street_address"], r["population_total"]) for r in population] == [
        (1, "市", "", "7"),
        (2, "その他", "住居表示未決定分", "0"),
        (3, "町丁", "青葉台一丁目", "3"),
        (4, "町丁", "神辺町旭丘・大字八尋", "4"),
    ]
    assert len(by_age) == 4 * 24
    assert [by_age[i]["age_group"] for i in (0, 1, 23)] == ["総数", "0～4歳", "110歳以上"]
    assert (by_age[23]["age_from"], by_age[23]["age_to"]) == ("110", "")
    assert (by_age[23]["population_total"], by_age[23]["population_male"]) == ("1", "1")


def test_parse_point_without_sex_by_age():
    ages = lambda name, h, male, female: [name, h, male + female, male, female, male + female, *[0] * 22]
    rows = [ages("合計", 1, 1, 2), ages("青葉台一丁目", 1, 1, 2)]
    population, by_age = tp.parse_point(date(2012, 3, 31), _csv(rows, tp._TOTAL_HEADER), "u")
    assert population[0]["population_male"] == "1"
    assert {(r["population_male"], r["population_female"]) for r in by_age} == {("", "")}
    assert by_age[1]["population_total"] == "3"


@pytest.mark.parametrize(
    "data,message",
    [
        (_csv(_rows(_line("合計", 4, _bands(2, 1), _bands(4)))), "合計の行と合いません"),
        (_csv(_rows()[1:]), "合計の行がありません"),
        (_csv(_rows() + [_rows()[2]]), "同じ名前"),
        (_csv([["合計", 0, 1, 0, 0, *[0] * 46]]), "男女の和"),
        (_csv([["合計", 0, 1, 1, 0, *[0] * 46]]), "年齢の和"),
        (_csv(_rows(), tp._SEX_HEADER[:-1]), "見出し"),
    ],
)
def test_parse_csv_rejects(data, message):
    with pytest.raises(ValueError, match=message):
        tp.parse_csv(data, "x")


def _package(*names: str, license_id="cc-by") -> dict:
    return {
        "license_id": license_id,
        "resources": [
            {"id": str(i), "name": name, "format": "CSV", "url": f"{tp.SITE}/{i}.csv"} for i, name in enumerate(names)
        ],
    }


def test_listing_reads_the_month_from_the_name():
    assert list(tp.listing(_package("2021年3月　町別人口一覧表"))) == [AS_OF]


@pytest.mark.parametrize(
    "package",
    [
        _package("2021年3月　町別人口一覧表", license_id="other"),
        _package("2021年4月　町別人口一覧表"),
        _package("2021年3月　町別人口一覧表", "2021年3月 町別人口一覧表"),
    ],
)
def test_listing_rejects(package):
    with pytest.raises((RuntimeError, ValueError)):
        tp.listing(package)


def test_select_points():
    points = [date(2020, 3, 31), date(2021, 3, 31), date(2021, 9, 30)]
    assert tp._select_points(points) == points
