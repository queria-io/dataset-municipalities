from datetime import date

import pytest

from municipalities import registry
from municipalities.operation_changes import check


ITEMS = {item["id"]: item for item in registry.items()}
URL = "https://data.example.test/population.csv"
POP = {"地域コード": "0001", "地域名": "青地区", "調査年月日": "2025-11-30",
       "総人口": "1,200", "女性": "700", "男性": "500", "source_url": URL}
AED = {"名称": "施設A", "ID": "0001", "緯度": "35", "経度": "140", "source_url": URL}


def test_unavailable_evidence_is_not_a_pass():
    assert check(ITEMS["aed"], [], [AED]) == {}
    assert check(ITEMS["aed"], [AED], []) == {"OP-08": 1}
    assert check(ITEMS["aed"], [AED], [AED | {"source_url": "https://other.example.test/aed"}]) == {}
    assert check(ITEMS["aed"], [AED], [AED, AED | {"source_url": None}]) == {}
    assert check(ITEMS["aed"], [AED | {"national_key": "123456:aed:id:1"}],
                 [AED | {"national_key": "023456:aed:id:1"}]) == {}


def test_count_decline_is_distinct_from_disappearance_and_source_migration():
    old = POP | {"source_url": "https://data.example.test/dataset/p/resource/a/download/pop_202511.csv"}
    latest = "https://data.example.test/dataset/p/resource/b/download/pop_202512.csv"
    row = POP | {"調査年月日": "2025-12-31", "source_url": latest}
    assert check(ITEMS["population"], [old, old], [row]) == {"OP-08": 1, "OP-10": 0, "OP-17": 0}
    assert check(ITEMS["population"], [row], [old]) == {"OP-17": 1}


def test_normalized_multiset_ignores_order_dates_presentation_and_corrections():
    other = POP | {"地域名": "赤地区", "地域コード": "0002"}
    current = {k: v for k, v in POP.items() if k != "source_url"}
    current.update({"総人口": "１２００.０", "地域コード": "1", "調査年月日": "2025-11-30 00:00:00",
                    "_fixes": ["date_format"], "national_key": "123456:population:id:1"})
    assert check(ITEMS["population"], [other, POP], [current, other], after_url=URL) == {
        "OP-08": 0, "OP-10": 0, "OP-17": 0, "OP-20": 0, "OP-21": 0,
    }
    assert check(ITEMS["aed"], [AED], [AED | {"ID": "1", "緯度": "140.0", "経度": "35"}])["OP-20"] == 0
    assert check(ITEMS["aed"], [AED | {"名称": "個人宅"}], [AED | {"名称": "見本宅"}])["OP-20"] == 0


def test_comparison_uses_published_owner_values_in_both_versions():
    item = ITEMS["cultural_property"]
    old = {"source_url": URL, "所有者等": "見本太郎"}
    assert check(item, [old], [old | {"所有者等": "個人"}])["OP-20"] == 0
    assert check(item, [old], [old | {"所有者等": "見本保存会"}])["OP-20"] == 1


def test_date_regression_does_not_assert_a_correction():
    assert check(ITEMS["population"], [POP], [POP | {"調査年月日": "2025/9/30"}]) == {
        "OP-08": 0, "OP-10": 0, "OP-17": 1, "OP-20": 1,
    }


@pytest.mark.parametrize("name,value", [("総人口", "1200人"), ("調査年月日", "翌月")])
def test_previously_parseable_column_became_text(name, value):
    result = check(ITEMS["population"], [POP], [POP | {name: value}])
    assert result["OP-10"] == 1
    assert result.get("OP-21", 0) == 0


def test_missing_column_is_not_recorded_as_an_overwrite():
    assert check(ITEMS["aed"], [AED], [{k: v for k, v in AED.items() if k != "緯度"}]) == {
        "OP-08": 0, "OP-10": 1,
    }


def test_suppressed_value_and_duplicate_key_do_not_imply_numeric_correction():
    suppressed = POP | {"総人口": "秘匿"}
    result = check(ITEMS["population"], [POP], [suppressed])
    assert result["OP-10"] == result["OP-21"] == 0
    assert result["OP-20"] == 1
    assert "OP-21" not in check(ITEMS["population"], [POP, POP], [POP | {"総人口": "1201"}])


def test_count_one_row_per_changed_area_and_period():
    other = POP | {"地域名": "赤地区", "地域コード": "0002"}
    changed = POP | {"総人口": "1202", "男性": "502"}
    result = check(ITEMS["population"], [POP, other], [other, changed])
    assert result["OP-21"] == result["OP-20"] == 1
    assert "OP-21" not in check(ITEMS["population"], [POP], [changed | {"地域コード": "0002"}])


def test_town_population_reads_typed_published_values():
    old = {"reference_date": date(2026, 1, 1), "area_name": "青地区", "population": 10,
           "households": 5, "出典URL": URL}
    new = {"reference_date": "2026-01-01", "area_name": "青地区", "population": "10", "households": "4"}
    assert check(ITEMS["town_population"], [old], [new], after_url=URL)["OP-21"] == 1


def test_backfilling_publisher_is_not_evidence_of_overwriting_a_file():
    before = POP | {"全国地方公共団体コード": ""}
    after = POP | {"全国地方公共団体コード": "012041", "_fixes": ["empty_code"]}
    assert check(ITEMS["population"], [before], [after])["OP-20"] == 0


def test_addition_of_a_new_month_is_not_a_correction_to_the_previous_month():
    new = POP | {"調査年月日": "2025-12-31", "総人口": "1300"}
    result = check(ITEMS["population"], [POP], [new, POP])
    assert result["OP-20"] == 1
    assert result["OP-21"] == 0
