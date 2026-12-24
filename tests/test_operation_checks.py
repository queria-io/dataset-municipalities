from copy import deepcopy
from datetime import date, datetime

from municipalities.operation_checks import check

CODE = "011002"
POP = {"id": "population", "row_name": "地域名"}
SITE = {"id": "evacuation_space", "row_name": "名称"}
CATALOG = {"id": "open_data_list", "row_name": "データセット_タイトル"}


def test_headers_instructions_and_samples_are_not_observations():
    rows = [
        {"地域名": "", "地方公共団体名": "", "総人口": "計", "男性": "男", "女性": "女"},
        {"総人口": "地区計", "男性": "地区計", "女性": "地区計"},
        {"総人口": "対象地域に居住する住民の総数を記載。", "男性": "対象地域の男性総数を記載。"},
        {"地方公共団体名": "○○市", "地域名": "○○市", "調査年月日": "2026-01-01", "総人口": "3600",
         "男性": "1800", "女性": "1799"},
        {"地方公共団体名": "見本市", "地域名": "東", "調査年月日": "2023-01-01", "総人口": "322",
         "男性": "172", "女性": "160"},
    ]
    original = deepcopy(rows)
    assert check(POP, CODE, rows, modified="2026-02-01") == {
        "OP-09": 3, "OP-12": 1, "OP-13": 1, "OP-11": 0, "OP-16": 0, "OP-17": 1,
    }
    assert rows == original


def test_zero_is_an_observation_but_suppression_is_not():
    rows = [{"総人口": n, "男性": 0, "女性": 0} for n in [0, "0.0", None, "-", "＊", "Ｘ", "秘匿", "未調査"]]
    result = check(POP, CODE, rows)
    assert result["OP-13"] == 0
    assert result["OP-16"] == 6
    for text in ["1,2", "unknown", "", "1.2", "-1", "9" * 5000]:
        assert "OP-13" not in check(POP, CODE, [{"総人口": text, "男性": 1, "女性": 1}])
    assert check(POP, CODE, [{"総人口": "３，６００", "男性": 1700, "女性": " 1900 "}])["OP-13"] == 0


def test_name_collisions_share_a_date_even_when_region_codes_differ():
    rows = [{"地域名": name, "調査年月日": day, "地域コード": code} for name, day, code in [
        ("東 区", date(2025, 1, 1), "01"),
        ("東区", "2025/1/1", "02"),
        ("東区", "2026-01-01 00:00:00", "02"),
        ("東区", "invalid", "03"),
    ]]
    result = check(POP, CODE, rows, modified=date(2027, 1, 1))
    assert result["OP-11"] == 2
    assert result["OP-17"] == 0  # Exactly 365 days from the latest date.
    assert check(POP, CODE, rows, modified=datetime(2027, 1, 2))["OP-17"] == 1
    assert check(POP, CODE, rows, modified="2023-12-01")["OP-17"] == 0
    assert "OP-17" not in check(POP, CODE, rows, modified="2026-02-29")
    assert "OP-17" not in check(POP, CODE, [{"調査年月日": "?"}], modified="2026-01-01")


def test_town_population_uses_its_own_schema():
    rows = [{"area_name": "東", "population": 0, "households": None, "reference_date": "2025-01-01"}]
    result = check({"id": "town_population", "row_name": "area_name"}, CODE, rows, modified="2026-01-02")
    assert result["OP-17"] == result["OP-16"] == 1
    assert result["OP-11"] == 0
    assert "OP-13" not in result


def test_only_the_publisher_code_is_compared_and_only_both_coordinates_missing_count():
    row = {"名称": "公園", "所在地_連結表記": "見本市", "所在地_全国地方公共団体コード": "212059",
           "全国地方公共団体コード": CODE, "災害種別_洪水": "", "災害種別_地震": "0", "緯度": 0, "経度": None}
    result = check(SITE, CODE, [
        row,
        row | {"全国地方公共団体コード": "212059", "緯度": " ", "災害種別_地震": ""},
        row | {"全国地方公共団体コード": "123456", "名称": "○○家住宅"},
        row | {"名称": "○○会館", "所在地_連結表記": "○○市"},
        row | {"名称": "名称", "所在地_連結表記": "所在地_連結表記"},
    ])
    assert result == {"OP-05": 1, "OP-06": 1, "OP-09": 1, "OP-12": 1, "OP-14": 1}


def test_catalog_blanks_and_explicit_status_are_distinct():
    row = {"データセット_更新頻度": "随時", "データセット_最終更新日": "2025-01-01",
           "ファイル_ライセンス": "", "ファイル_利用規約": "https://example.org/terms",
           "ファイル_ステータス": "更新停止予定", "データセット_連絡先名称": "", "データセット_連絡先FormURL": "https://example.org"}
    second = row | {"データセット_連絡先FormURL": "　", "ファイル_利用規約": "", "データセット_更新頻度": None,
                    "ファイル_ステータス": "公開終了"}
    assert check(CATALOG, CODE, [row, second]) == {"OP-02": 1, "OP-03": 1, "OP-22": 1, "OP-23": 1}
    assert "OP-22" not in check(CATALOG, CODE, [{"ファイル_ステータス": ""}])


def test_missing_evidence_is_not_a_clean_check():
    assert check(SITE, CODE, []) == {}
    assert check(SITE, CODE, [{"所在地_全国地方公共団体コード": "212059"}]) == {}
    assert check(POP, CODE, [{"全国地方公共団体コード": None}]) == {}
    assert check(CATALOG, CODE, [{}]) == {}


def test_english_coordinates_do_not_treat_zero_as_blank():
    rows = [{"latitude": None, "longitude": ""}, {"latitude": 0, "longitude": 0}]
    assert check({"id": "residential_address"}, CODE, rows) == {"OP-14": 1}
