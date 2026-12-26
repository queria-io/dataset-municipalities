"""豊中市の町丁目別の世帯数・人口と年齢別人口の取得処理のテスト。"""

import csv
from datetime import date

import pytest

from pipelines import town_population as tp


def _csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        csv.writer(file).writerows([header, *rows])
    return path


AGE_HEADER = ["ID", "基準日", "町丁目別", "年齢", "男数", "女数", "合計"]


def test_town_name_joins_the_two_sources():
    assert tp._town_name("中桜塚\U000e0101１丁目") == "中桜塚1丁目"
    assert tp._town_name("今在家?町") == "今在家町"
    assert tp._town_name("蛍池中町１丁目") == tp._town_name("螢池中町1丁目") == "螢池中町1丁目"


def test_select_points_takes_nearest_to_january_and_latest():
    points = [date(2007, 10, 1), date(2008, 4, 1), date(2008, 10, 1), date(2009, 4, 1), date(2009, 10, 1)]
    assert tp._select_points(points) == [date(2008, 4, 1), date(2009, 4, 1), date(2009, 10, 1)]


def test_read_ages(tmp_path):
    path = _csv(tmp_path / "a.csv", AGE_HEADER, [["1", "2015/4/1", "旭丘", "0", "1", "2", "3"]])
    assert tp.read_ages(path, "町丁目別") == {date(2015, 4, 1): {"旭丘": {0: (1, 2)}}}


def test_read_ages_rejects_wrong_total(tmp_path):
    path = _csv(tmp_path / "a.csv", AGE_HEADER, [["1", "2015-04-01", "旭丘", "0", "1", "2", "4"]])
    with pytest.raises(ValueError, match="男女の和"):
        tp.read_ages(path, "町丁目別")


def test_repair_uses_block_row_only_when_it_matches_households():
    towns = {"旭丘": {0: (1, 1)}, "岡町": {0: (2, 2)}}
    blocks = {"旭丘": {0: (5, 5)}, "岡町": {0: (9, 9)}}
    households = {"旭丘": (4, 10, 5, 5), "岡町": (2, 6, 3, 3)}
    assert tp.repair_towns(towns, blocks, households, "x") == {"旭丘": {0: (5, 5)}, "岡町": {0: (2, 2)}}


@pytest.mark.parametrize("as_of", [date(2016, 4, 1), date(2027, 4, 1)])
def test_check_ages_rejects_difference_from_city(as_of):
    with pytest.raises(ValueError, match="市全域"):
        tp.check_ages(as_of, {"旭丘": {0: (1, 1)}}, {0: (2, 1)}, {"旭丘": (1, 2, 1, 1)})


def test_check_ages_allows_missing_towns_before_complete_period():
    tp.check_ages(date(2008, 4, 1), {"旭丘": {0: (1, 1)}}, {0: (2, 1)}, None)


def test_check_ages_split_difference_still_compares_totals():
    towns, households = {"旭丘": {0: (1, 1)}}, {"旭丘": (1, 2, 1, 1)}
    tp.check_ages(date(2026, 4, 1), towns, {1: (1, 1)}, households)
    with pytest.raises(ValueError, match="市全域"):
        tp.check_ages(date(2026, 4, 1), towns, {1: (2, 1)}, households)


def test_age_rows_fill_missing_ages_and_group_top():
    rows = tp.age_rows(date(2016, 4, 1), {"旭丘": {100: (1, 2), 105: (0, 1)}}, {100: (1, 3)}, {"旭丘": "u"}, "c")
    assert len(rows) == 204
    town = {row["age_group"]: row for row in rows if row["row_type"] == "町丁"}
    assert town["100歳以上"]["population_total"] == town["総数"]["population_total"] == "4"
    assert town["0歳"]["population_total"] == "0"


def test_population_rows_sum_city():
    rows = tp.population_rows(date(2016, 1, 1), {"a": (1, 3, 1, 2), "b": (2, 4, 2, 2)}, "u")
    assert rows[0]["row_type"] == "市" and rows[0]["household_total"] == "3" and rows[0]["population_total"] == "7"
