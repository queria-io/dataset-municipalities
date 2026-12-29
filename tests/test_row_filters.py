from datetime import date

from municipalities import judge


def properties(*rows):
    columns = [
        {"name": "名称", "requirement": "必須", "format": "文字列"},
        {"name": "文化財分類", "requirement": "必須", "format": "文字列"},
        {"name": "員数（数）", "requirement": "任意", "format": "数値（半角数字）"},
        {"name": "名称_通称", "requirement": "任意", "format": "文字列"},
        {"name": "ID", "requirement": "推奨", "format": "文字列"},
    ]
    header = ["名称", "指定区分", "員数（数）", "名称_通称", "ID", "指定年月日"]
    item = {"id": "cultural_property", "row_name": "名称", "identifiers": []}
    return judge.judge(item, columns, {"指定区分": "文化財分類"}, [header, *rows], "", "", date.today())


def test_exclude_repeated_headings_sections_and_continuations_before_deduplication():
    result = properties(
        ["名　称", "指定区分", "員数（数）"],
        ["", "考古資料"],
        ["", "", "", "", "", "（追加指定）"],
        ["", "", "", "", "", "（追加指定名称変更）"],
        ["名称", "建造物"],
        ["石橋", ""],
        ["", "建造物", "", "古橋"],
        ["", "建造物", "", "", "P1"],
    )
    assert [r["名称"] for r in result.rows] == ["名称", "石橋", "", ""]
    assert [i.count for i in result.issues if i.label == "separator_row"] == [4]
    assert all(i.label != "duplicate_row" for i in result.issues)


def test_only_remove_commas_between_groups_of_three_digits():
    values = ["70,2", "1,23,456", "1234,567", "1,234.5,678", "1,200", " -12,345,678.9 "]
    result = properties(*[["石橋", "建造物", v] for v in values])
    assert [r["員数（数）"] for r in result.rows] == values[:4] + ["1200", "-12345678.9"]
    assert [i.count for i in result.issues if i.label == "number_format"] == [2]
    assert [r["_fixes"] for r in result.rows] == [[], [], [], [], ["number_format"], ["number_format"]]
