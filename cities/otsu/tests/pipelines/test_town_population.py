"""大津市「地域・年齢別人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2022, 3, 31)


def _values(households, male: int, female: int) -> list:
    """世帯数、総人口、男、女、年齢階級ごとの男・女（人数はすべて 0～4歳）。"""
    return [households, male + female, male, female, male, female, *[0] * 34]


def _csv(lines: list[tuple], dated: int) -> bytes:
    """lines は (地域名, 備考, 値)。先頭の dated 行だけ調査年月日を入れる。"""
    header = ["調査年月日", "地域名", "備考", *tp._VALUE_COLUMNS]
    rows = [header]
    for index, (name, note, values) in enumerate(lines):
        cells = ["X"] * len(tp._VALUE_COLUMNS) if values is None else ["" if v is None else f"{v:,}" for v in values]
        rows.append(["2022/3/31" if index < dated else "", name, note, *cells])
    return "".join(",".join(f'"{c}"' for c in row) + "\r\n" for row in rows).encode("utf-8-sig")


DISTRICTS = [("市全体", "", _values(1012, 1003, 1004)), ("小松", "", _values(10, 3, 4)), ("堅田", "", _values(1002, 1000, 1000))]
TOWNS = [
    ("北小松", "小松", _values(8, 2, 3)),
    ("北比良", "小松", None),
    ("衣川一丁目", "堅田", _values(1002, 1000, 1000)),
]


def _tree(towns=TOWNS, districts=DISTRICTS):
    town = tp.read_rows(_csv(towns, len(towns)), AS_OF, "町丁")
    district = None if districts is None else tp.read_rows(_csv(districts, 1), AS_OF, "学区")
    return tp.build_tree(town, district, "x")


# 衣川一丁目が 2 つの学区に行を持つ時点
SPLIT_DISTRICTS = [
    ("市全体", "", _values(1016, 1008, 1008)),
    *DISTRICTS[1:],
    ("仰木の里東", "", _values(4, 5, 4)),
]
SPLIT_TOWNS = [*TOWNS, ("衣川一丁目", "仰木の里東", _values(4, 5, 4))]


def test_point_rows_suffix_district_only_at_points_with_split():
    names = [r["street_address"] for r in tp.point_rows(_tree(), AS_OF, "town", "district")[0]]
    assert "衣川一丁目" in names and not any("（" in name for name in names)


def test_point_rows_follow_districts_and_keep_suppressed_towns():
    population, by_age = tp.point_rows(_tree(SPLIT_TOWNS, SPLIT_DISTRICTS), AS_OF, "town", "district")
    assert [(r["row_type"], r["street_address"], r["population_total"], r["source_url"]) for r in population] == [
        ("市", "", "2016", "district"),
        ("学区", "小松", "7", "district"),
        ("町丁", "北小松", "5", "town"),
        ("町丁", "北比良", "", "town"),
        ("学区", "堅田", "2000", "district"),
        ("町丁", "衣川一丁目（堅田）", "2000", "town"),
        ("学区", "仰木の里東", "9", "district"),
        ("町丁", "衣川一丁目（仰木の里東）", "9", "town"),
    ]
    assert len(by_age) == len(population) * 19
    assert by_age[0]["age_group"] == "総数"
    assert (by_age[18]["age_group"], by_age[18]["age_from"], by_age[18]["age_to"]) == ("85歳以上", "85", "")


def test_without_district_file_uses_city_row_of_town_file():
    towns = [("市全体", "", DISTRICTS[0][2]), *TOWNS]
    population, _ = tp.point_rows(_tree(towns, None), AS_OF, "town", "town")
    assert [r["row_type"] for r in population] == ["市", "町丁", "町丁", "町丁"]
    with pytest.raises(ValueError, match="全市の行"):
        _tree(TOWNS, None)


@pytest.mark.parametrize(
    "towns",
    [
        # 秘匿が無いのに学区より小さい
        [("北小松", "小松", _values(8, 2, 3)), TOWNS[2]],
        # 秘匿の 1 町丁で説明できない世帯数の差
        [("北小松", "小松", _values(7, 2, 3)), TOWNS[1], TOWNS[2]],
        # 町丁の和が学区より大きい
        [("北小松", "小松", _values(8, 4, 4)), TOWNS[1], TOWNS[2]],
        # 秘匿のある時点で、人口だけが上限を超えて少ない
        [*TOWNS[:2], ("衣川一丁目", "堅田", _values(1002, 989, 1000))],
    ],
)
def test_build_tree_rejects_wrong_sums(towns):
    with pytest.raises(ValueError, match="町丁の和"):
        _tree(towns)


def test_read_rows_rejects_another_date_and_wrong_age_sum():
    with pytest.raises(ValueError, match="調査年月日"):
        tp.read_rows(_csv(TOWNS, 3), date(2023, 3, 31), "x")
    wrong = _values(8, 2, 3)
    wrong[4] += 1
    with pytest.raises(ValueError, match="年齢の和"):
        tp.read_rows(_csv([("北小松", "小松", wrong)], 1), AS_OF, "x")


def test_select_points_takes_nearest_to_january_and_latest():
    points = [date(2024, 3, 31), date(2024, 9, 30), date(2025, 9, 30), date(2026, 3, 31), date(2026, 9, 30)]
    assert tp._select_points(points) == [date(2024, 3, 31), date(2024, 9, 30), date(2026, 3, 31), date(2026, 9, 30)]


def _package(title: str, license_id: str = "cc-by") -> dict:
    return {"title": title, "name": "n", "license_id": license_id, "resources": [{"format": "CSV", "url": "u"}]}


def test_listing_reads_titles_and_license():
    town, district = tp.listing(
        [
            _package("地域・年齢別人口【町丁別】（平成28年3月31日時点）"),
            _package("地域・年齢別人口　（令和元年9月30日時点）"),
            _package("地域・男女別人口【町丁別・旧大津市】（平成17年3月31日時点）"),
        ]
    )
    assert list(town) == [date(2016, 3, 31)]
    assert list(district) == [date(2019, 9, 30)]
    with pytest.raises(RuntimeError, match="ライセンス"):
        tp.listing([_package("地域・年齢別人口【町丁別】（平成28年3月31日時点）", "cc-by-nc")])
