"""学区別、町丁目別の世帯数と人口（各年1月1日現在の Excel）の取得処理のテスト。"""

import pytest

from pipelines.town_population import (
    INDEX_URL,
    _excel_links,
    WARD_CODES,
    _is_block,
    _number,
    _parse,
    _parse_flat,
    _parse_sheet,
    _year_pages,
)

URL = "https://example.test/cc0021f_2601.xlsx"


def test_year_pages_are_the_links_with_the_table_title():
    index = (
        '<a href="../../../../../shisei/toukei/1003703/1003706/1003721/1045213.html">令和8年　学区別、町丁目(字)別、世帯数、公簿人口(区別)</a>'
        '<a href="../../../../../shisei/toukei/1003703/1003706/1003721/1003738.html">平成18年から平成20年　学区別、町丁目(字)別、世帯数、公簿人口(区別)</a>'
        '<a href="../../../../../shisei/toukei/1003703/1003706/1003707.html">毎月1日現在の世帯数と人口(全市・区別)</a>'
    )
    base = "https://www.city.nagoya.jp/shisei/toukei/1003703/1003706/1003721/"
    assert INDEX_URL.startswith(base)
    assert _year_pages(index) == [base + "1045213.html", base + "1003738.html"]


def test_excel_links_take_only_january_first_and_convert_the_era():
    page = "https://www.city.nagoya.jp/shisei/toukei/1003703/1003706/1003721/1045213.html"
    html = (
        '<a href="../../../../../_res/a/cc0021f_2601.xlsx" target="_blank">令和8年1月1日現在の学区別、町丁目(字)別、世帯数、公簿人口(区別) （Excel 517.7 KB）</a>'
        '<a href="../../../../../_res/a/cc0021f_2611.xlsx" target="_blank">令和8年11月1日現在の学区別、町丁目(字)別、世帯数、公簿人口(区別) （Excel 666.8 KB）</a>'
        '<a href="../../../../../_res/a/cc0021f_0601.xls" target="_blank">平成18年1月1日現在の学区別</a>'
        '<a href="../../../../../_res/a/cc0021f_1905.xlsx" target="_blank">令和元年5月1日現在の学区別</a>'
        '<a href="../../../../../_res/a/cc0021f_1901.xlsx" target="_blank">平成31年1月1日現在の学区別</a>'
    )
    assert _excel_links(page, html) == {
        2026: "https://www.city.nagoya.jp/_res/a/cc0021f_2601.xlsx",
        2006: "https://www.city.nagoya.jp/_res/a/cc0021f_0601.xls",
        2019: "https://www.city.nagoya.jp/_res/a/cc0021f_1901.xlsx",
    }


def test_number_accepts_floats_fullwidth_digits_and_dashes():
    assert _number(86805.0) == "86805"
    assert _number("１，２３４") == "1234"
    assert _number(None) == ""
    assert _number("-") == ""
    with pytest.raises(ValueError):
        _number("あ")


_HEADER = [
    [None, None, None, "学区別、町丁目別世帯数及び人口", None, None, None, "《公簿人口》"],
    [None, None, None, None, "（千種区）", None, None, None],
    ["町・丁目名", None, None, None, "世 帯 数", "人\u3000\u3000\u3000口", None, None],
    [None, None, None, None, None, "総  数", "男", "女"],
    [None] * 8,
]

_BODY = [
    ["千種区", None, None, None, 30, 60, 28, 32],
    [None] * 8,
    [None, "千種", None, None, 10, 20, 9, 11],
    [None, None, "青柳町", None, 4, 8, 4, 4],
    [None, None, None, "７丁目", 4, 8, 4, 4],
    [None, None, "今池二丁目", None, 6, 12, 5, 7],
    [None, None, None, "８番", 6, 12, 5, 7],
    [None, "千石", None, None, 20, 40, 19, 21],
    [None, None, "千石一丁目", None, 20, 40, 19, 21],
    [None, None, "鍋屋上野町", None, 10, 20, 9, 11],
    [None, None, None, "字東脇", 8, 15, 7, 8],
    [None, None, None, "下記以外", 2, 5, 2, 3],
    ["※注記の行", None, None, None, None, None, None, None],
]


def test_parse_sheet_keeps_ward_district_town_and_sub_rows_and_skips_blocks_and_notes():
    rows = _parse_sheet(_HEADER + _BODY, "千種区", 2026, URL, 1)

    assert [(r["area_level"], r["school_district"], r["street_address"]) for r in rows] == [
        ("0", "", ""),
        ("1", "千種", ""),
        ("2", "千種", "青柳町"),
        ("3", "千種", "青柳町７丁目"),
        ("2", "千種", "今池二丁目"),
        ("1", "千石", ""),
        ("2", "千石", "千石一丁目"),
        ("2", "千石", "鍋屋上野町"),
        ("3", "千石", "鍋屋上野町字東脇"),
        ("3", "千石", "鍋屋上野町下記以外"),
    ]
    assert rows[2] == {
        "year": "2026",
        "row_order": 3,
        "city_code": "23101",
        "city_and_county": "千種区",
        "area_level": "2",
        "school_district": "千種",
        "street_address": "青柳町",
        "household_total": "4",
        "population_total": "8",
        "population_male": "4",
        "population_female": "4",
        "source_url": URL,
    }


def test_parse_sheet_reads_the_layout_with_names_in_a_single_indented_column():
    header = [
        ["", "学区別、町丁目別世帯数及び人口", "", "", "", "", "《公簿人口》"],
        ["", "", "（千種区）", "", "", "", "平成21年1月1日現在"],
        ["町・丁目名", "世 帯 数", "人\u3000\u3000口", "", "", "前年同月", ""],
        ["", "", "総  数", "男", "女", "人  口", "増  減"],
    ]
    body = [
        ["千種区\u3000\u3000          ", 30, 60, 28, 32, 59, 1],
        ["          ", "", "", "", "", "", ""],
        ["  千種\u3000\u3000        ", 30, 60, 28, 32, 59, 1],
        ["      青柳町\u3000\u3000\u3000    \u3000\u3000", 30, 60, 28, 32, 59, 1],
        ["          \u3000\u3000７丁目", 30, 60, 28, 32, 59, 1],
    ]
    rows = _parse_sheet(header + body, "千種区", 2009, URL, 1)
    assert [(r["area_level"], r["school_district"], r["street_address"], r["population_total"]) for r in rows] == [
        ("0", "", "", "60"),
        ("1", "千種", "", "60"),
        ("2", "千種", "青柳町", "60"),
        ("3", "千種", "青柳町７丁目", "60"),
    ]


def test_parse_sheet_rejects_a_town_before_its_school_district():
    body = [["千種区", None, None, None, 1, 2, 1, 1], [None, None, "青柳町", None, 1, 2, 1, 1]]
    with pytest.raises(ValueError):
        _parse_sheet(_HEADER + body, "千種区", 2026, URL, 1)


def test_parse_flat_builds_ward_and_district_rows_from_the_total_sheet():
    town_rows = [
        ["学区別町丁目別", "", "", "", "", "", "平成１８年１月１日現在", "", ""],
        ["区", "学区", "町・丁目", "世帯数", "総数", "男", "女", "前年", "増減"],
        ["千種区\u3000\u3000", "千種\u3000\u3000", "青柳町\u3000\u3000\u3000", 198, 408, 184, 224, 404, 4],
        ["", "", "                    \u3000\u3000７丁目", 198, 408, 184, 224, 404, 4],
        ["", "", "今池二丁目\u3000\u3000\u3000", 205, 376, 188, 188, 377, -1],
        ["", "千石\u3000\u3000", "千石一丁目\u3000\u3000", 10, 20, 9, 11, 20, 0],
    ]
    total_rows = [
        ["", "", "", "", "", "", "平成１８年１月１日現在", "", ""],
        ["区", "統計学区", "統計学区名称", "世帯数", "総数", "男", "女", "前年", "増減"],
        ["千種", "", "", 413, 804, 381, 423, 800, 4],
        ["", 2103.0, "千種\u3000\u3000", 403, 784, 372, 412, 780, 4],
        ["", 2110.0, "千石\u3000\u3000", 10, 20, 9, 11, 20, 0],
        ["", 2110.0, "千石\u3000\u3000", 10, 20, 9, 11, 20, 0],
    ]
    rows = _parse_flat(town_rows, total_rows, 2006, URL)

    assert [(r["area_level"], r["school_district"], r["street_address"], r["population_total"]) for r in rows] == [
        ("0", "", "", "804"),
        ("1", "千種", "", "784"),
        ("2", "千種", "青柳町", "408"),
        ("3", "千種", "青柳町７丁目", "408"),
        ("2", "千種", "今池二丁目", "376"),
        ("1", "千石", "", "20"),
        ("2", "千石", "千石一丁目", "20"),
    ]
    assert [r["row_order"] for r in rows] == [1, 2, 3, 4, 5, 6, 7]


def test_parse_flat_rejects_a_school_district_total_with_different_values():
    town_rows = [[], [], ["千種区", "千石", "千石一丁目", 10, 20, 9, 11, 20, 0]]
    total_rows = [
        [],
        [],
        ["千種", "", "", 10, 20, 9, 11, 20, 0],
        ["", 2110, "千石", 10, 20, 9, 11, 20, 0],
        ["", 2110, "千石", 11, 21, 9, 12, 20, 1],
    ]
    with pytest.raises(ValueError):
        _parse_flat(town_rows, total_rows, 2006, URL)


def test_is_block_only_for_numbered_blocks():
    assert _is_block("８番") and _is_block("１０番") and _is_block("27番")
    assert not _is_block("７丁目") and not _is_block("字東脇") and not _is_block("下記以外")
    assert not _is_block("中村公園内")


def test_parse_sheet_reads_the_layout_with_six_name_columns_of_2007_and_2008():
    header = [
        ["", "", "", "", "", "", "学区別、町丁目別世帯数及び人口", "", "", "", ""],
        ["", "", "", "", "", "", "", "（千種区）", "", "", ""],
        ["町・丁目名", "", "", "", "", "", "世 帯 数", "人\u3000\u3000口", "", "", "前年同月"],
        ["", "", "", "", "", "", "", "総  数", "男", "女", "人  口"],
        [""] * 11,
    ]
    body = [
        ["千種区\u3000\u3000", "", "", "", "", "", 30, 60, 28, 32, 59],
        ["", "千種\u3000\u3000", "", "", "", "", 30, 60, 28, 32, 59],
        ["", "", "青柳町", "", "", "", 4, 8, 4, 4, 8],
        ["", "", "", "", "７丁目", "", 4, 8, 4, 4, 8],
        ["", "", "今池二丁目", "", "", "", 26, 52, 24, 28, 51],
        ["", "", "", "", "８番", "", 13, 19, 8, 11, 17],
        ["", "", "", "", "下記以外", "", 13, 33, 16, 17, 34],
    ]
    rows = _parse_sheet(header + body, "千種区", 2007, URL, 1)
    assert [(r["area_level"], r["street_address"], r["population_total"]) for r in rows] == [
        ("0", "", "60"),
        ("1", "", "60"),
        ("2", "青柳町", "8"),
        ("3", "青柳町７丁目", "8"),
        ("2", "今池二丁目", "52"),
        ("3", "今池二丁目下記以外", "33"),
    ]


def _write_workbook(path, sheets):
    import openpyxl

    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in sheets:
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)


def _ward_sheet(ward):
    return _HEADER + [
        [ward, None, None, None, 10, 20, 9, 11],
        [None, "学区", None, None, 10, 20, 9, 11],
        [None, None, "町", None, 10, 20, 9, 11],
        [None, None, None, "１番", 10, 20, 9, 11],
    ]


def test_parse_strips_spaces_from_ward_sheet_names_and_needs_all_16_wards(tmp_path):
    # 年によって「東　区」（全角空白）と「東区」が混在する
    names = [ward.replace("区", "　区") if len(ward) == 2 else ward for ward in WARD_CODES]
    path = tmp_path / "2010.xlsx"
    _write_workbook(path, [(name, _ward_sheet(name.replace("\u3000", ""))) for name in names])
    rows = _parse(path, 2010, URL)
    assert len(rows) == 16 * 3
    assert {r["city_and_county"]: r["city_code"] for r in rows} == WARD_CODES

    short = tmp_path / "2011.xlsx"
    _write_workbook(short, [(name, _ward_sheet(name)) for name in list(WARD_CODES)[:15]])
    with pytest.raises(ValueError):
        _parse(short, 2011, URL)

    unknown = tmp_path / "2012.xlsx"
    _write_workbook(unknown, [("集計", _ward_sheet("千種区"))])
    with pytest.raises(ValueError):
        _parse(unknown, 2012, URL)


def test_parse_dispatches_the_two_sheet_layout_of_2006(tmp_path):
    town_rows = [["学区別町丁目別", "", "", "", "", "", "平成１８年１月１日現在", "", ""], ["区", "学区", "町・丁目", "世帯数", "総数", "男", "女", "前年", "増減"]]
    total_rows = [["", "", "", "", "", "", "平成１８年１月１日現在", "", ""], ["区", "統計学区", "統計学区名称", "世帯数", "総数", "男", "女", "前年", "増減"]]
    for number, ward in enumerate(WARD_CODES):
        town_rows.append([ward + "\u3000\u3000", "学区\u3000\u3000", "町\u3000\u3000", 10, 20, 9, 11, 20, 0])
        total_rows.append([ward.removesuffix("区"), "", "", 10, 20, 9, 11, 20, 0])
        total_rows.append(["", 2100 + number, "学区\u3000\u3000", 10, 20, 9, 11, 20, 0])
    path = tmp_path / "2006.xlsx"
    _write_workbook(path, [("町丁目別", town_rows), ("学区計", total_rows)])

    rows = _parse(path, 2006, URL)
    assert len(rows) == 16 * 3
    assert {r["area_level"] for r in rows} == {"0", "1", "2"}
    assert [r["row_order"] for r in rows] == list(range(1, 16 * 3 + 1))
