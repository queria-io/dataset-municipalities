"""川崎市「町丁別世帯数・人口」「町丁別年齢別人口」の取得処理のテスト。"""

import json
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    WARD_CODES,
    _WARD_BY_DIGIT,
    _age_urls,
    _as_of,
    _band,
    _excel_urls,
    _number,
    _parse_ward_sheet,
    _point_pages,
    _select_points,
    _town_name,
    parse_age,
    parse_population,
)

URL = "https://example.test/170/0000/1234_data.xlsx"


def test_as_of_is_the_month_end_in_the_label():
    assert _as_of("令和7年町丁別世帯数・人口　12月末日現在[2026年6月15日]") == date(2025, 12, 31)
    assert _as_of("平成24年町丁別世帯数・人口　6月末日現在") == date(2012, 6, 30)
    assert _as_of("令和元年町丁別年齢別人口　9月末日現在[2019年10月25日]") == date(2019, 9, 30)
    assert _as_of("町丁別年齢別人口(平成11年3月末日現在)[2012年2月28日]") == date(1999, 3, 31)
    assert _as_of("町丁別年齢別人口(平成23年12月末現在)[2012年2月28日]") == date(2011, 12, 31)
    assert _as_of("令和2年2月末日現在") == date(2020, 2, 29)
    # 4月1日・10月1日現在と書き、使っている数値は前月末の値
    assert _as_of("平成8年町丁別世帯数・人口　4月1日現在(使用している数値は平成8年3月末日現在)") == date(1996, 3, 31)
    assert _as_of("平成10年町丁別世帯数・人口　10月1日現在(使用している数値は平成10年9月末日現在)") == date(1998, 9, 30)
    assert _as_of("かわさきスペシャルサポーター") is None


def test_number_accepts_floats_text_and_the_source_marks():
    assert _number(86805.0) == "86805"
    assert _number("１，２３４") == "1234"
    assert _number("             -") == ""
    assert _number("－") == ""
    assert _number("X") == ""
    assert _number("") == ""
    assert _number(None) == ""
    with pytest.raises(ValueError):
        _number("あ")
    with pytest.raises(ValueError):
        _number(1.5)


def test_town_name_removes_spaces_and_makes_digits_half_width_but_keeps_other_spellings():
    assert _town_name("木月1丁目\u3000\u3000") == "木月1丁目"
    assert _town_name("木月１丁目") == "木月1丁目"
    assert _town_name("王禅寺　西") == "王禅寺西"
    # 「ヶ」と「ケ」、「祇」と「祗」の違いは原典のまま
    assert _town_name("梶ヶ谷２丁目") == "梶ヶ谷2丁目"
    assert _town_name("梶ケ谷2丁目") == "梶ケ谷2丁目"


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    pages = {}
    for year in (1996, 1997, 1998):
        pages[date(year, 3, 31)] = f"m{year}"
        pages[date(year, 9, 30)] = f"s{year}"
    for year in (2005, 2006):
        for month, day in ((3, 31), (6, 30), (9, 30), (12, 31)):
            pages[date(year, month, day)] = f"{year}{month}"
    pages[date(2007, 3, 31)] = "2007"
    # 1996 は 1996-03-31（90日）、1997 は 1996-09-30（93日）より 1997-03-31（89日）、1998 は 1998-03-31、1999 は 1998-09-30（93日）、
    # 2000〜2004 は 183 日以内の時点が無いので無し、2005 は 2005-03-31、2006 は 2005-12-31、2007 は 2006-12-31。最新の 2007-03-31 も残す
    assert list(_select_points(pages)) == [
        date(1996, 3, 31),
        date(1997, 3, 31),
        date(1998, 3, 31),
        date(1998, 9, 30),
        date(2005, 3, 31),
        date(2005, 12, 31),
        date(2006, 12, 31),
        date(2007, 3, 31),
    ]


def test_band_takes_five_year_bands_only():
    assert _band(" 0～4歳") == (0, 4)
    assert _band("95～99歳") == (95, 99)
    assert _band("100～104歳") == (100, 104)
    assert _band("115歳～") == (115, None)
    assert _band("115～") == (115, None)
    # 年齢3区分と、各歳の最後の「119歳～」
    assert _band("0～14歳") is None
    assert _band("0歳～14歳") is None
    assert _band("15～64歳") is None
    assert _band("65歳～") is None
    assert _band("65-") is None
    assert _band("119歳～") is None
    assert _band(40.0) is None


def test_excel_urls_skip_the_list_of_offices():
    html = (
        '<a href="/170/cmsfiles/contents/0000114/114013/1912kawa.xls">川崎区</a>'
        '<a href="/170/cmsfiles/contents/0000114/114013/chouchou(r0112).xls">管区</a>'
        '<a href="/170/cmsfiles/contents/0000114/114013/1912opendata.CSV">CSV</a>'
        '<a href="/170/cmsfiles/contents/0000114/114013/1912kawa.xls">川崎区</a>'
    )
    page = "https://www.city.kawasaki.jp/170/page/0000114013.html"
    assert _excel_urls(page, html) == ["https://www.city.kawasaki.jp/170/cmsfiles/contents/0000114/114013/1912kawa.xls"]


def test_age_urls_take_ward_totals_and_towns_but_not_office_totals():
    base = "https://www.city.kawasaki.jp/x/"
    names = ["1512city.xls", "1512kawa.xls", "1512kawaku.xls", "1512kawacho.xls", "1512dai.xls", "1512daicho.xls", "2212all.xls", "tyobetsu202603.xlsx"]
    assert _age_urls([base + n for n in names]) == [base + n for n in ["1512kawa.xls", "1512kawacho.xls", "1512daicho.xls", "2212all.xls", "tyobetsu202603.xlsx"]]


def test_point_pages_follow_year_pages_and_both_kinds_of_point_pages(monkeypatch):
    index = "https://www.city.kawasaki.jp/shisei/category/51-4-3-5-0-0-0-0-0-0.html"
    pages = {
        index: (
            '<a href="/shisei/category/51-4-3-5-36-0-0-0-0-0.html">令和7年</a>'
            '<a href="/shisei/category/51-4-3-5-5-0-0-0-0-0.html">平成24年</a>'
        ),
        "https://www.city.kawasaki.jp/shisei/category/51-4-3-5-36-0-0-0-0-0.html": (
            '<a href="/170/page/0000183671.html">令和7年町丁別世帯数・人口　12月末日現在[2026年6月15日]</a>'
            '<a href="/170/page/0000142974.html">かわさきスペシャルサポーター</a>'
        ),
        "https://www.city.kawasaki.jp/shisei/category/51-4-3-5-5-0-0-0-0-0.html": (
            '<a href="/shisei/category/51-4-3-5-5-4-0-0-0-0.html">平成24年町丁別世帯数・人口　12月末日現在</a>'
            '<a href="/170/page/0000164223.html">昭和35(1960)～平成7(1995)年町丁別世帯数・人口</a>'
        ),
    }
    monkeypatch.setattr(tp, "_text", lambda url: pages[url])
    assert _point_pages(index, "町丁別世帯数") == {
        date(2025, 12, 31): "https://www.city.kawasaki.jp/170/page/0000183671.html",
        date(2012, 12, 31): "https://www.city.kawasaki.jp/shisei/category/51-4-3-5-5-4-0-0-0-0.html",
    }


def _ward_sheet(ward, towns, *, code_column=False, offices=()):
    """区のシートの行。見出しの文字で列を探すので、町丁コードの列や右の余分な列があってもよい。
    towns は (名前, [世帯数, 人口, 男, 女])。offices は (管区の名前, 町丁の番号のリスト)。"""
    lead = [None] if code_column else []
    rows = [[None] * 8, [*lead, "町\u3000丁\u3000名", "世\u3000帯\u3000数", "人口", "男", "女", "前年同月人口"]]
    body = [[*lead, ward, *[sum(t[1][i] for t in towns) for i in range(4)], None]]
    for office, members in offices:
        body.append([*lead, office, *[sum(towns[m][1][i] for m in members) for i in range(4)], None])
        for m in members:
            name, values = towns[m]
            body.append([*lead, name + "\u3000\u3000", *values, None])
    if not offices:
        for name, values in towns:
            body.append([*lead, name + "\u3000", *values, None])
    return rows + body


def _write(path: Path, sheets: dict[str, list[list]]) -> Path:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def _all_wards(code_column=False):
    sheets = {}
    for index, ward in enumerate(WARD_CODES):
        towns = [(f"{ward[0]}町１丁目", [10 + index, 30 + index, 14, 16 + index]), (f"{ward[0]}町２丁目", [5, 12, 6, 6])]
        sheets[ward.replace("区", "　区")] = _ward_sheet(ward, towns, code_column=code_column)
    return sheets


def test_parse_ward_sheet_finds_columns_by_the_header_and_cleans_names():
    towns = [("旭町1丁目", [10, 30, 14, 16]), ("旭町2丁目", [5, 12, 6, 6])]
    rows = _parse_ward_sheet(_ward_sheet("川崎区", towns, code_column=True), "川崎区")
    assert [(r["level"], r["name"], r["values"]) for r in rows] == [
        ("ward", "川崎区", ["15", "42", "20", "22"]),
        ("town", "旭町1丁目", ["10", "30", "14", "16"]),
        ("town", "旭町2丁目", ["5", "12", "6", "6"]),
    ]


def test_parse_ward_sheet_marks_offices_and_keeps_suppressed_and_empty_towns():
    sheet = [
        [None, None, None, None, None],
        ["町丁名", "世帯数", "人口", "男", "女"],
        ["川崎区", 10, 20, 9, 11],
        ["区役所", 10, 20, 9, 11],
        ["浮島町", "X", "X", "X", "X"],
        ["旭町", 10, 20, 9, 11],
        ["扇島", "－", "－", "－", "－"],
    ]
    rows = _parse_ward_sheet(sheet, "川崎区")
    assert [(r["level"], r["name"], r["values"]) for r in rows] == [
        ("ward", "川崎区", ["10", "20", "9", "11"]),
        ("office", "川崎区役所", ["10", "20", "9", "11"]),
        ("town", "浮島町", ["", "", "", ""]),
        ("town", "旭町", ["10", "20", "9", "11"]),
        ("town", "扇島", ["", "", "", ""]),
    ]


def test_parse_ward_sheet_rejects_a_sheet_that_starts_with_another_ward():
    sheet = [["町丁名", "世帯数", "人口", "男", "女"], ["幸区", 1, 2, 1, 1]]
    with pytest.raises(ValueError):
        _parse_ward_sheet(sheet, "川崎区")


def test_parse_population_reads_seven_ward_sheets(tmp_path):
    path = _write(tmp_path / "all.xlsx", _all_wards())
    rows = parse_population(date(2020, 3, 31), [(URL, path)])

    wards = [r for r in rows if r["row_type"] == "区"]
    assert [r["city_code"] for r in wards] == ["14131", "14132", "14133", "14134", "14135", "14136", "14137"]
    assert [r["city_and_county"] for r in wards][:2] == ["川崎区", "幸区"]
    assert len(rows) == 7 * 3
    assert rows[0] == {
        "year": "2020",
        "as_of_date": "2020-03-31",
        "row_order": 1,
        "city_code": "14131",
        "city_and_county": "川崎区",
        "row_type": "区",
        "street_address": "",
        "household_total": "15",
        "population_total": "42",
        "population_male": "20",
        "population_female": "22",
        "source_url": URL,
    }
    assert rows[1]["street_address"] == "川町1丁目"
    assert [r["row_order"] for r in rows] == list(range(1, len(rows) + 1))


def test_parse_population_takes_the_first_file_that_has_a_ward(tmp_path):
    first = _write(tmp_path / "a.xlsx", {k: v for k, v in _all_wards().items() if k.startswith(("川", "幸"))})
    rest = _write(tmp_path / "b.xlsx", _all_wards())
    rows = parse_population(date(2020, 3, 31), [("https://example.test/a.xlsx", first), ("https://example.test/b.xlsx", rest)])
    urls = {r["city_and_county"]: r["source_url"] for r in rows}
    assert urls["川崎区"] == "https://example.test/a.xlsx"
    assert urls["幸区"] == "https://example.test/a.xlsx"
    assert urls["麻生区"] == "https://example.test/b.xlsx"


def test_parse_population_fails_when_a_ward_is_missing(tmp_path):
    path = _write(tmp_path / "all.xlsx", {k: v for k, v in _all_wards().items() if not k.startswith("麻")})
    with pytest.raises(ValueError, match="7区"):
        parse_population(date(2020, 3, 31), [(URL, path)])


def test_parse_population_fails_when_the_towns_of_an_office_do_not_add_up(tmp_path):
    sheets = _all_wards()
    towns = [("旭町", [10, 30, 14, 16]), ("港町", [5, 12, 6, 6])]
    sheet = _ward_sheet("川崎区", towns, offices=[("区役所", [0, 1])])
    sheet[-1][1] += 1  # 港町の世帯数を1つ増やす
    sheets["川崎　区"] = sheet
    path = _write(tmp_path / "all.xlsx", sheets)
    with pytest.raises(ValueError, match="合いません"):
        parse_population(date(2020, 3, 31), [(URL, path)])


def _modern_population_sheet():
    head = ["年月", "都道府県", "市区町村", "行政区コード", "行政区名", "区分コード", "区分名", "管区コード", "管区名", "町丁コード", "町丁名", "世帯数", "人口（計）", "人口（男）", "人口（女）"]
    rows = [head, [202603, "神奈川県", "川崎市", 14130, "全市", 0, "市計", 99, "川崎市", None, None, 700, 1400, 700, 700]]
    for index, ward in enumerate(WARD_CODES):
        rows += [
            [202603, "神奈川県", "川崎市", 14131 + index, ward, 1, "行政区計", 10, ward, None, None, 10, 20, 9, 11],
            [202603, "神奈川県", "川崎市", 14131 + index, ward, 2, "管区計", 10, ward + "役所", None, None, 10, 20, 9, 11],
            [202603, "神奈川県", "川崎市", 14131 + index, ward, 3, "町丁計", 10, ward + "役所", 10001, "旭町　", 4, 8, 4, 4],
            [202603, "神奈川県", "川崎市", 14131 + index, ward, 3, "町丁計", 10, ward + "役所", 10002, "港町", 6, 12, 5, 7],
        ]
    return rows


def test_parse_population_reads_the_2026_workbook_by_ward_name(tmp_path):
    path = _write(tmp_path / "tyobetsu202603.xlsx", {"1_管区別一覧": [["x"]], "2_町丁別世帯数・人口": _modern_population_sheet()})
    rows = parse_population(date(2026, 3, 31), [(URL, path)])
    assert len(rows) == 7 * 3
    assert [(r["city_and_county"], r["row_type"], r["street_address"], r["population_total"]) for r in rows[:3]] == [
        ("川崎区", "区", "", "20"),
        ("川崎区", "町丁", "旭町", "8"),
        ("川崎区", "町丁", "港町", "12"),
    ]
    assert {r["city_and_county"]: r["city_code"] for r in rows}["宮前区"] == "14136"


def _band_rows(values):
    """年齢別のブロックの行（階級と合計）。values は {(下限, 上限): (男, 女, 計)}。各歳の行と年齢3区分の行も混ぜる。"""
    rows = []
    for (low, high), (m, f, t) in values.items():
        label = f"{low}～{high}歳" if high is not None else f"{low}歳～"
        rows.append([label, m, f, t] + [""] * 8)
        rows.append([float(low), 1, 1, 2] + [""] * 8)
    rows.append(["0～14歳", 1, 1, 2, "15～64歳", 1, 1, 2, "65歳～", 1, 1, 2])
    return rows


def _age_block(code, name, base, *, unknown=None):
    """5歳階級20＋100歳以上の4階級（100〜104・105〜109・110〜114・115歳以上）の値が (base, base+1, 2*base+1) のブロック。"""
    values = {(low, low + 4): (base, base + 1, 2 * base + 1) for low in range(0, 115, 5)}
    values[(115, None)] = (0, 0, 0)
    total = [sum(v[i] for v in values.values()) for i in range(3)]
    rows = [[float(code), name, "", ""] + [""] * 8, ["年齢", "男", "女", "計"] * 3]
    rows += _band_rows(values)
    if unknown:
        rows.append([""] * 8 + ["年齢不詳", *unknown])
        total = [a + b for a, b in zip(total, unknown)]
    rows.append([""] * 8 + ["合計", *total])
    rows.append([""] * 12)
    return rows


def _age_sheets():
    """区ごとのファイル（区の合計）、管区の町丁のファイル、全市のファイルを1つのブックにまとめた形。"""
    sheets = {}
    for index, ward in _WARD_BY_DIGIT.items():
        rows = [["\u3000町丁別年齢別人口統計"] + [""] * 11]
        rows += _age_block(index, ward + "計", 100)
        sheets[ward] = rows
    towns = []
    for index, ward in _WARD_BY_DIGIT.items():
        towns += _age_block(index * 10000 + 1, "旭町１丁目\u3000\u3000", 10)
        towns += _age_block(index * 10000 + 2, "港町", 20, unknown=(1, 0, 1))
    sheets["町丁"] = towns
    sheets["管区"] = _age_block(10, "川崎区役所", 50) + _age_block(0, "全市", 500)
    return sheets


def test_parse_age_reads_bands_top_band_unknown_and_total(tmp_path):
    path = _write(tmp_path / "all.xlsx", _age_sheets())
    rows = parse_age(date(2020, 3, 31), [(URL, path)])

    # 区の合計7ブロック（22行）と、町丁14ブロック（旭町は22行、港町は年齢不詳があって23行）
    assert len(rows) == 7 * 22 + 7 * 22 + 7 * 23
    first = [r for r in rows if r["row_order"] == 1]
    assert [r["age_group"] for r in first] == [
        *[f"{low}～{low + 4}歳" for low in range(0, 100, 5)],
        "100歳以上",
        "総数",
    ]
    assert first[0] == {
        "year": "2020",
        "as_of_date": "2020-03-31",
        "row_order": 1,
        "city_code": "14131",
        "city_and_county": "川崎区",
        "row_type": "区",
        "street_address": "",
        "age_group": "0～4歳",
        "age_from": "0",
        "age_to": "4",
        "population_total": "201",
        "population_male": "100",
        "population_female": "101",
        "source_url": URL,
    }
    top = next(r for r in first if r["age_group"] == "100歳以上")
    # 100〜104・105〜109・110〜114 の3階級と、115歳以上（0）の合計
    assert (top["age_from"], top["age_to"], top["population_male"]) == ("100", "", "300")
    total = next(r for r in first if r["age_group"] == "総数")
    assert (total["age_from"], total["age_to"]) == ("", "")
    assert total["population_total"] == str(sum(int(r["population_total"]) for r in first if r["age_group"] != "総数"))

    unknown = [r for r in rows if r["age_group"] == "年齢不詳"]
    assert len(unknown) == 7
    assert unknown[0]["street_address"] == "港町"
    assert unknown[0]["population_total"] == "1"
    # 年齢不詳を足した和が総数になる
    block = [r for r in rows if r["row_order"] == unknown[0]["row_order"]]
    assert sum(int(r["population_total"]) for r in block if r["age_group"] != "総数") == int(
        next(r for r in block if r["age_group"] == "総数")["population_total"]
    )


def test_parse_age_orders_a_ward_total_first_and_then_its_towns_by_ward(tmp_path):
    path = _write(tmp_path / "all.xlsx", _age_sheets())
    rows = parse_age(date(2020, 3, 31), [(URL, path)])
    order = {}
    for r in rows:
        order[r["row_order"]] = (r["city_code"], r["row_type"], r["street_address"])
    assert [order[i] for i in (1, 2, 3, 4)] == [
        ("14131", "区", ""),
        ("14131", "町丁", "旭町1丁目"),
        ("14131", "町丁", "港町"),
        ("14132", "区", ""),
    ]


def test_parse_age_takes_the_ward_total_from_the_single_office_code(tmp_path):
    """麻生区だけ、区の合計がコード 7 ではなく管区のコード 70（麻生区役所）で出る Excel がある。"""
    sheets = _age_sheets()
    rows = [sheets["麻生区"][0], *_age_block(70, "麻生区役所", 100)]
    sheets["麻生区"] = rows
    path = _write(tmp_path / "all.xlsx", sheets)
    result = parse_age(date(2020, 3, 31), [(URL, path)])
    assert {r["city_and_county"] for r in result if r["row_type"] == "区"} == set(WARD_CODES)


def test_parse_age_keeps_a_suppressed_block_as_null_values(tmp_path):
    sheets = _age_sheets()
    block = _age_block(10003, "浮島町", 0)
    for row in block:
        for i, cell in enumerate(row):
            if isinstance(cell, (int, float)) and i % 4 != 0 and not isinstance(cell, bool):
                row[i] = "X"
    sheets["町丁"] += block
    path = _write(tmp_path / "all.xlsx", sheets)
    rows = parse_age(date(2025, 12, 31), [(URL, path)])
    suppressed = [r for r in rows if r["street_address"] == "浮島町"]
    assert len(suppressed) == 22
    assert {r["population_total"] for r in suppressed} == {""}


def test_parse_age_fails_when_a_ward_total_is_missing(tmp_path):
    sheets = _age_sheets()
    del sheets["麻生区"]
    path = _write(tmp_path / "all.xlsx", sheets)
    with pytest.raises(ValueError, match="7区"):
        parse_age(date(2020, 3, 31), [(URL, path)])


def test_parse_age_fails_when_a_band_is_missing(tmp_path):
    sheets = _age_sheets()
    sheets["川崎区"] = [r for r in sheets["川崎区"] if not (isinstance(r[0], str) and r[0].startswith("45～49"))]
    path = _write(tmp_path / "all.xlsx", sheets)
    with pytest.raises(ValueError, match="45～49歳"):
        parse_age(date(2020, 3, 31), [(URL, path)])


def test_parse_age_reads_a_block_whose_code_is_two_codes_joined_by_a_middle_dot(tmp_path):
    """2005年3月末から2008年3月末の中原区の木月住吉町の先頭の行は、コードが「30025・30085」の文字列。"""
    sheets = _age_sheets()
    block = _age_block(30025, "木月住吉町", 40)
    block[0][0] = "30025・30085"
    sheets["町丁"] += block
    path = _write(tmp_path / "all.xlsx", sheets)
    rows = parse_age(date(2005, 3, 31), [(URL, path)])
    town = [r for r in rows if r["street_address"] == "木月住吉町"]
    assert len(town) == 22
    assert (town[0]["city_and_county"], town[0]["age_group"], town[0]["population_total"]) == ("中原区", "0～4歳", "81")


def test_parse_age_stops_when_a_block_head_cannot_be_read(tmp_path):
    sheets = _age_sheets()
    block = _age_block(30025, "木月住吉町", 40)
    block[0][0] = "コード不明"
    sheets["町丁"] += block
    path = _write(tmp_path / "all.xlsx", sheets)
    with pytest.raises(ValueError, match="先頭の行"):
        parse_age(date(2005, 3, 31), [(URL, path)])


def test_parse_age_adds_the_blocks_of_one_town_that_has_two_codes(tmp_path):
    """2004年12月末までは、木月住吉町が30025と30085の2ブロックに分かれて出る。足して1つの町丁にする。"""
    sheets = _age_sheets()
    sheets["町丁"] += _age_block(30025, "木月住吉町", 1) + _age_block(30085, "木月住吉町", 100)
    path = _write(tmp_path / "all.xlsx", sheets)
    rows = parse_age(date(2004, 12, 31), [(URL, path)])
    town = [r for r in rows if r["street_address"] == "木月住吉町"]
    assert len(town) == 22
    assert next(r for r in town if r["age_group"] == "0～4歳")["population_male"] == "101"
    assert next(r for r in town if r["age_group"] == "総数")["population_male"] == str(sum(range(0)) + 23 * 101)


def test_parse_age_does_not_add_a_block_that_two_files_both_have(tmp_path):
    sheets = _age_sheets()
    first = _write(tmp_path / "a.xlsx", sheets)
    second = _write(tmp_path / "b.xlsx", sheets)
    once = parse_age(date(2020, 3, 31), [(URL, first)])
    twice = parse_age(date(2020, 3, 31), [(URL, first), ("https://example.test/b.xlsx", second)])
    assert twice == once


def test_parse_age_keeps_a_total_when_every_band_is_suppressed(tmp_path):
    """2025年12月末の浮島町: 階級はすべて X で、総数だけに値がある。"""
    sheets = _age_sheets()
    block = _age_block(10003, "浮島町", 0)
    for row in block:
        if not (isinstance(row[8], str) and row[8] == "合計"):
            for i, cell in enumerate(row):
                if isinstance(cell, (int, float)) and i % 4 != 0:
                    row[i] = "X"
    block[-2] = [""] * 8 + ["合計", 1, 0, 1]
    sheets["町丁"] += block
    path = _write(tmp_path / "all.xlsx", sheets)
    rows = parse_age(date(2025, 12, 31), [(URL, path)])
    town = {r["age_group"]: r for r in rows if r["street_address"] == "浮島町"}
    assert town["0～4歳"]["population_total"] == ""
    assert town["100歳以上"]["population_total"] == ""
    assert (town["総数"]["population_total"], town["総数"]["population_male"], town["総数"]["population_female"]) == ("1", "1", "0")


def _modern_age_sheet():
    head = ["年月", "都道府県", "市区町村", "行政区コード", "行政区名", "区分コード", "区分名", "管区コード", "管区名", "町丁コード", "町丁名", "年齢", "人口（計）", "人口（男）", "人口（女）"]
    rows = [head]
    for index, ward in enumerate(WARD_CODES):
        for kind, code, name in ((1, None, None), (2, None, None), (3, 10001, "旭町　")):
            if kind == 2:
                continue
            for age in range(120):
                male = 2 if age < 100 else 1
                rows.append([202603, "神奈川県", "川崎市", 14131 + index, ward, kind, "x", 10, ward, code, name, age, male + 1, male, 1])
    return rows


def test_parse_age_aggregates_the_2026_single_ages_into_bands(tmp_path):
    path = _write(tmp_path / "tyobetsu202603.xlsx", {"3_町丁別年齢別人口": _modern_age_sheet()})
    rows = parse_age(date(2026, 3, 31), [(URL, path)])
    first = [r for r in rows if r["row_order"] == 1]
    assert len(first) == 22
    assert (first[0]["age_group"], first[0]["population_male"], first[0]["population_female"]) == ("0～4歳", "10", "5")
    top = next(r for r in first if r["age_group"] == "100歳以上")
    assert (top["population_male"], top["population_female"]) == ("20", "20")
    total = next(r for r in first if r["age_group"] == "総数")
    assert total["population_male"] == str(100 * 2 + 20)
    assert [(r["city_code"], r["row_type"], r["street_address"]) for r in rows if r["age_group"] == "総数"][:2] == [
        ("14131", "区", ""),
        ("14131", "町丁", "旭町"),
    ]


def test_download_writes_ndjson_and_source(tmp_path, monkeypatch):
    population = _write(tmp_path / "p.xlsx", _all_wards())
    age = _write(tmp_path / "a.xlsx", _age_sheets())

    monkeypatch.setattr(tp, "population_points", lambda: {date(2020, 3, 31): "https://example.test/p"})
    monkeypatch.setattr(tp, "age_points", lambda: {date(2020, 3, 31): "https://example.test/a"})
    monkeypatch.setattr(
        tp,
        "_page_urls",
        lambda pages: {
            as_of: (page, ["https://example.test/170/1/pop.xlsx" if page.endswith("/p") else "https://example.test/170/2/all.xlsx"])
            for as_of, page in pages.items()
        },
    )
    files = {"https://example.test/170/1/pop.xlsx": population, "https://example.test/170/2/all.xlsx": age}
    monkeypatch.setattr(tp, "_get", lambda url: files[url].read_bytes())

    dest = tmp_path / "data"
    tp.download_town_population(str(dest))

    population_rows = [json.loads(line) for line in (dest / "town_population.ndjson").read_text(encoding="utf-8").splitlines()]
    age_rows = [json.loads(line) for line in (dest / "town_population_by_age.ndjson").read_text(encoding="utf-8").splitlines()]
    source = [json.loads(line) for line in (dest / "source.ndjson").read_text(encoding="utf-8").splitlines()]
    assert len(population_rows) == 7 * 3
    assert len(age_rows) == 7 * 22 + 7 * 22 + 7 * 23
    assert [(s["kind"], s["as_of_date"], s["status"]) for s in source] == [
        ("population", "2020-03-31", "downloaded"),
        ("age", "2020-03-31", "downloaded"),
    ]

    # 2回目は、直近の時点なので取得し直す。古い時点なら取得済みのファイルを使う
    tp.download_town_population(str(dest))
    again = [json.loads(line) for line in (dest / "source.ndjson").read_text(encoding="utf-8").splitlines()]
    assert {s["status"] for s in again} == {"downloaded"}
