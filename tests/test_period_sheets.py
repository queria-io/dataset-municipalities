import io

import openpyxl

from municipalities import read


def workbook(*sheets: tuple[str, list[list]]) -> bytes:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, rows in sheets:
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def names(data: bytes) -> list[str]:
    return [row[0] for row in read.read(data, "XLSX").rows]


def test_sheets_split_by_month_are_one_table():
    data = workbook(
        ("2025年12月", [[None, None], ["施設名称", "営業の種類"], ["A", "飲食店営業"]]),
        ("2026年4月（更新含む）", [[None, None], ["施設名称", "営業の種類"], ["B", "菓子製造業"]]),
    )
    assert read.read(data, "XLSX").rows[1:] == [["施設名称", "営業の種類"], ["A", "飲食店営業"], ["B", "菓子製造業"]]


def test_columns_are_matched_by_name():
    data = workbook(("R6", [["年度", "NO", "データ名称"], ["R6", 1, "A"]]), ("R3", [["データ名称", "NO"], ["B", 2]]))
    assert read.read(data, "XLSX").rows[1:] == [["R6", "1", "A"], ["", "2", "B"]]


def test_example_and_other_sheets_are_not_added():
    header = ["名称", "住所"]
    assert names(workbook(("入力", [header, ["A", ""]]), ("記載例", [header, ["例", ""]]))) == ["名称", "A"]
    assert names(workbook(("R6", [header, ["A", ""]]), ("R5", [["区分", "件数"], ["B", 1]]))) == ["名称", "A"]
    assert names(workbook(("R6", [header, ["A", ""]]), ("記載例", [header, ["例", ""]]))) == ["名称", "A"]


def test_a_named_sheet_is_read_alone():
    data = workbook(("R6", [["名称"], ["A"]]), ("R5", [["名称"], ["B"]]))
    assert read.read(data, "XLSX", sheet="R5").rows == [["名称"], ["B"]]
