from datetime import date

from municipalities import judge

COLUMNS = [
    {"name": "全国地方公共団体コード", "requirement": "推奨", "format": "文字列"},
    {"name": "名称", "requirement": "必須", "format": "文字列"},
    {"name": "所在地_連結表記", "requirement": "必須", "format": "文字列"},
    {"name": "緯度", "requirement": "推奨", "format": "文字列"},
    {"name": "経度", "requirement": "推奨", "format": "文字列"},
    {"name": "収容人数", "requirement": "任意", "format": "数値（半角数字）"},
]
ITEM = {"row_name": "名称", "identifiers": ["全国地方公共団体コード", "緯度", "経度"]}
LABELS = {
    "rows_before_header": {"requirement": "レコードの単位"},
    "total_row": {"requirement": "レコードの単位"},
    "example_row": {"requirement": "レコードの単位"},
    "renamed_column": {"requirement": "項目の統一"},
    "empty_code": {"requirement": "共通コード"},
    "latlng_swapped": {"requirement": "共通コード"},
    "stale": {"requirement": "バージョン"},
}
TODAY = date(2026, 12, 2)


def run(rows, modified="2026-11-01"):
    return judge.judge(ITEM, COLUMNS, {"住所": "所在地_連結表記"}, rows, "252018", modified, TODAY)


def labels(result):
    return [i.label for i in result.issues]


def test_check_digit():
    assert judge.check_digit("25201") == "252018"
    assert judge.valid_lg_code("252018")
    assert not judge.valid_lg_code("252019")


def test_clean_file_has_no_issues():
    rows = [
        ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度", "収容人数"],
        ["252018", "A小学校", "滋賀県大津市1", "35.0", "135.9", "100"],
    ]
    result = run(rows)
    assert result.issues == []
    assert judge.stage(True, result.issues, LABELS) == 3


def test_fixes_are_labeled_and_the_stage_stays_on_the_published_file():
    rows = [
        ["AED一覧"],
        ["全国地方公共団体コード", "名称", "住所", "緯度", "経度", "収容人数"],
        ["", "A小学校", "滋賀県大津市1", "135.9", "35.0", "1,200"],
        ["", "合計", "", "", "", "1,200"],
    ]
    result = run(rows)
    assert labels(result) == [
        "rows_before_header", "renamed_column", "total_row",
        "empty_code", "latlng_swapped", "number_format",
    ]
    [row] = result.rows
    assert row["全国地方公共団体コード"] == "252018"
    assert (row["緯度"], row["経度"]) == ("35.0", "135.9")
    assert row["収容人数"] == "1200"
    assert row["_fixes"] == ["empty_code", "latlng_swapped", "number_format"]
    assert judge.stage(True, result.issues, LABELS | {"number_format": {"requirement": "項目の統一"}}) == 1


def test_drops_sample_rows_left_in_a_file():
    rows = [
        ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度"],
        ["252018", "○○公民館", "北海道札幌市厚別区2○-○ ○○ビル1階", "35.0", "135.9"],
        ["252018", "○○家住宅", "滋賀県大津市1", "35.0", "135.9"],
    ]
    result = run(rows)
    assert labels(result) == ["example_row"]
    assert [r["名称"] for r in result.rows] == ["○○家住宅"]


def test_only_code_issues_make_stage_2():
    rows = [
        ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度"],
        ["252018", "A小学校", "滋賀県大津市1", "", ""],
    ]
    assert judge.stage(True, run(rows).issues, LABELS) == 2


def test_stale_does_not_lower_the_stage():
    rows = [
        ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度"],
        ["252018", "A小学校", "滋賀県大津市1", "35.0", "135.9"],
    ]
    result = run(rows, modified="2024-01-01")
    assert labels(result) == ["stale"]
    assert judge.stage(True, result.issues, LABELS) == 3


def test_another_layout_gets_one_label_and_no_rows():
    result = run([["校区", "0歳", "1歳"], ["A校区", "10", "12"]])
    assert labels(result) == ["other_format"]
    assert result.rows == []


def test_not_published_is_stage_0():
    assert judge.stage(False, [], LABELS) == 0


def test_missing_lg_code_column_is_filled_with_the_publisher():
    rows = [
        ["名称", "所在地_連結表記", "緯度", "経度"],
        ["A小学校", "滋賀県大津市1", "35.0", "135.9"],
    ]
    result = run(rows)
    assert [(i.label, i.column, i.fixed) for i in result.issues] == [
        ("missing_code", "全国地方公共団体コード", True),
    ]
    assert result.rows[0]["全国地方公共団体コード"] == "252018"
    assert result.rows[0]["_fixes"] == ["missing_code"]
    assert judge.stage(True, result.issues, LABELS | {"missing_code": {"requirement": "共通コード"}}) == 2



def test_linkdata_schema_rows_do_not_become_records():
    rows = [
        ["#property", "名称", "住所", "緯度", "経度"],
        ["#object_type_xsd", "string", "string", "string", "string"],
        ["#property_context", "Assertion", "Assertion", "Assertion", "Assertion"],
        ["1", "A小学校", "滋賀県大津市1", "35.0", "135.9"],
    ]
    [row] = run(rows).rows
    assert row["名称"] == "A小学校"
    assert row["所在地_連結表記"] == "滋賀県大津市1"



def test_spreadsheet_midnight_is_normalized_for_date_columns():
    columns = [{"name": "名称", "requirement": "必須", "format": "文字列"},
               {"name": "調査年月日", "requirement": "必須", "format": "日付（YYYY-MM-DD）"}]
    rows = [
        ["名称", "調査年月日"],
        ["地区A", "2026-03-12 00:00:00"],
        ["地区B", "2026-03-12"],
        ["地区C", "2026-03-12 01:30:00"],
    ]
    result = judge.judge({"row_name": "名称", "identifiers": []}, columns, {}, rows, "", "", TODAY)
    assert [row["調査年月日"] for row in result.rows] == [
        "2026-03-12", "2026-03-12", "2026-03-12 01:30:00",
    ]
    assert [row["_fixes"] for row in result.rows] == [["date_format"], [], []]


def test_values_are_checked_against_the_definition_and_fixed_only_when_derivable():
    columns = COLUMNS + [{"name": "名称_カナ", "requirement": "推奨", "format": "文字列（全角カナ）"},
                         {"name": "法人番号", "requirement": "推奨", "format": "文字列（半角数字）"}]
    rows = [
        [c["name"] for c in columns],
        ["252018", "", "滋賀県大津市1", "35.0", "135.9", "", "ｴｰ", "8.00002E+12"],
        ["252018", "B小学校", "滋賀県大津市2", "", "", "", "ビー", "8000020252018"],
    ]
    result = judge.judge(ITEM, columns, {}, rows, "252018", "2026-11-01", TODAY)
    assert {(i.label, i.column, i.count, i.fixed) for i in result.issues} == {
        ("empty_value", "名称", 1, False),
        ("value_format", "名称_カナ", 1, True),
        ("value_format", "法人番号", 1, False),
        ("empty_code", "緯度", 1, False),
        ("empty_code", "経度", 1, False),
    }
    assert result.rows[0]["名称_カナ"] == "エー" and "value_format" in result.rows[0]["_fixes"]
    assert result.rows[0]["法人番号"] == "8.00002E+12"
