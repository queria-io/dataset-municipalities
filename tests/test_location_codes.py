from datetime import date

import pytest

from municipalities import judge

LOCATION = "所在地_全国地方公共団体コード"


def location_codes(publisher, *values):
    item = {"row_name": "名称", "identifiers": [LOCATION]}
    columns = [{"name": name, "requirement": "必須", "format": "文字列"} for name in ("名称", LOCATION)]
    rows = [["名称", LOCATION], *[[f"施設{i}", value] for i, value in enumerate(values)]]
    return judge.judge(item, columns, {}, rows, publisher, "", date(2026, 12, 28))


@pytest.mark.parametrize(("publisher", "original", "expected"), [
    ("010006", "14346", "014346"),  # 秩父別町
    ("010006", "２５２０１", "252018"),  # 大津市
    ("010006", "12203", "012203"),  # 士別市
    ("120006", "12203", "122033"),  # 市川市
])
def test_location_code_uses_registered_candidates(publisher, original, expected):
    result = location_codes(publisher, original)
    assert result.rows[0][LOCATION] == expected
    assert result.rows[0]["_fixes"] == ["invalid_lg_code"]
    assert result.issues == [judge.Issue("invalid_lg_code", LOCATION, count=1, fixed=True)]


def test_ambiguous_and_unknown_location_codes_stay_as_published():
    result = location_codes("252018", "12203", " ９９９９９ ", "14346", "014346", "")
    assert [row[LOCATION] for row in result.rows] == ["12203", " ９９９９９ ", "014346", "014346", ""]
    assert [row["_fixes"] for row in result.rows] == [[], [], ["invalid_lg_code"], [], []]
    assert judge.Issue("invalid_lg_code", LOCATION, count=2) in result.issues
    assert judge.Issue("invalid_lg_code", LOCATION, count=1, fixed=True) in result.issues
    assert judge.Issue("empty_code", LOCATION, count=1) in result.issues


def test_location_contradicted_by_municipality_is_not_confirmed():
    item = {"row_name": "名称", "identifiers": [LOCATION]}
    header = ["名称", LOCATION, "所在地_都道府県", "所在地_市区町村"]
    columns = [{"name": n, "requirement": "必須", "format": "文字列"} for n in header]
    result = judge.judge(item, columns, {}, [header, ["公園", "62014", "山形県", "東村山郡山辺町"]],
                         "062014", "", date.today())
    assert result.rows[0][LOCATION] == "62014"
    assert judge.Issue("invalid_lg_code", LOCATION, count=1) in result.issues
