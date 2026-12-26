from rdflib import Graph

from municipalities import judge, shacl

ITEM = {"id": "aed", "name": "AED設置箇所一覧"}
COLUMNS = [
    {"name": "全国地方公共団体コード", "requirement": "推奨", "format": "文字列（半角数字）"},
    {"name": "名称", "requirement": "必須", "format": "文字列"},
    {"name": "名称_カナ", "requirement": "推奨", "format": "文字列（全角カナ）"},
    {"name": "開始時間", "requirement": "条件付き", "format": "時刻（hh:mm）"},
    {"name": "法人番号", "requirement": "推奨", "format": "文字列（半角数字）"},
]
GOOD = {"全国地方公共団体コード": "131016", "名称": "区役所", "名称_カナ": "クヤクショ", "開始時間": "08:30",
        "法人番号": "8000020131016"}
ROWS = [
    GOOD | {"名称": ""},
    GOOD | {"名称_カナ": "ｸﾔｸｼｮ", "開始時間": "午前8時30分"},
    GOOD | {"法人番号": "8.00002E+12", "開始時間": "8:30"},
    GOOD | {"全国地方公共団体コード": "131017"},
]


def test_shapes_parse_as_turtle():
    assert len(Graph().parse(data=shacl.shapes(ITEM, COLUMNS), format="turtle")) > 0


def test_a_row_that_follows_the_definition_passes():
    assert shacl.check(ITEM, COLUMNS, [GOOD]) == {}
    assert shacl.validate_rdf(ITEM, COLUMNS, [GOOD]) == {}


def test_rows_are_counted_by_column_rule_and_whether_queria_can_fix_them():
    assert shacl.check(ITEM, COLUMNS, ROWS) == {
        ("名称", "empty", False): 1,
        ("名称_カナ", "format", True): 1,
        ("開始時間", "format", True): 1,
        ("開始時間", "format", False): 1,
        ("法人番号", "format", False): 1,
        ("全国地方公共団体コード", "check_digit", False): 1,
    }


def test_the_direct_check_agrees_with_pyshacl():
    direct = {}
    for (column, kind, _), n in shacl.check(ITEM, COLUMNS, ROWS).items():
        direct[(column, kind)] = direct.get((column, kind), 0) + n
    assert direct == shacl.validate_rdf(ITEM, COLUMNS, ROWS)


def test_check_digit_agrees_with_the_judge():
    codes = [judge.check_digit(f"{n:05d}") for n in range(1000, 48000, 97)]
    wrong = [c[:5] + str((int(c[5]) + 1) % 10) for c in codes]
    rows = [GOOD | {"全国地方公共団体コード": c} for c in codes + wrong]
    assert shacl.check(ITEM, COLUMNS, rows) == {("全国地方公共団体コード", "check_digit", False): len(wrong)}
    assert shacl.validate_rdf(ITEM, COLUMNS, rows) == {("全国地方公共団体コード", "check_digit"): len(wrong)}


def test_kana_may_hold_brackets_and_digits_but_not_half_width_kana_or_kanji():
    def kinds(value):
        return shacl.check(ITEM, COLUMNS, [GOOD | {"名称_カナ": value}])

    assert kinds("コミュニティーバス（ヒガシグチ1447ゴウシャ）") == {}
    assert kinds("ﾐｶｹﾞﾉﾓﾘ") == {("名称_カナ", "format", True): 1}
    assert kinds("区役所") == {("名称_カナ", "format", False): 1}
