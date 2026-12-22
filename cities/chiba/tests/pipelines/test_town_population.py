"""千葉市「町丁別人口及び世帯数」「町丁別年齢別人口」の取得処理のテスト。"""

from datetime import date, datetime
from pathlib import Path

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    WARD_CODES,
    _age_sheet_date,
    _Book,
    _int,
    _listing,
    _number,
    _population_sheet_date,
    _select_points,
    _sheet_points,
    _town_name,
    parse_age,
    parse_population,
)

WARDS = list(WARD_CODES)
URL = "https://example.test/documents/cho_zin2025.xlsx"
AGE_URL = "https://example.test/documents/01_tyu_tyo2025.xls"


def _book(tmp_path: Path, name: str, sheets: dict[str, list[list]]) -> _Book:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for row in rows:
            ws.append(row)
    path = tmp_path / name
    wb.save(path)
    return _Book(path)


def _population_b(as_of: date, towns: dict[str, list[tuple[str, int, int, int, int, int]]]) -> list[list]:
    """区名・住所・世帯数・日本人－男・日本人－女・外国人－男・外国人－女・総合計：人口（2017 年 12 月末からの形）。"""
    rows = [["住民基本台帳人口", None], [datetime(as_of.year, as_of.month, as_of.day)], ["区名", "住所", "世帯数", "日本人－男", "日本人－女", "外国人－男", "外国人－女", "総合計：人口"]]
    for ward, entries in towns.items():
        totals = [sum(e[i] for e in entries) for i in range(1, 6)]
        for k, (name, household, jm, jf, fm, ff) in enumerate(entries):
            rows.append([ward if k == 0 else None, name, household, jm, jf, fm, ff, jm + jf + fm + ff])
        rows.append([f"{ward}合計", None, totals[0], totals[1], totals[2], totals[3], totals[4], sum(totals[1:])])
    rows.append(["総合計", None, 0, 0, 0, 0, 0, 0])
    return rows


def _town_b(count: int = 2) -> dict[str, list]:
    return {ward: [(f"{ward[:1]}町{i}丁目", 10 * i, 5 * i, 6 * i, i, 2 * i) for i in range(1, count + 1)] for ward in WARDS}


def _population_a(label: str, wards: dict[str, list[tuple[str, int, int, int, int]]], breakdown: bool = True) -> list[list]:
    """町丁名・人口総数・人口（男）・人口（女）・世帯数（2016 年までの形）。"""
    rows = [["千葉市町丁別人口"], [None], [None], [label], ["町丁名", "人口総数", "人口（男）", "人口（女）", "世帯数"]]
    for ward, entries in wards.items():
        rows.append(["町丁名", "人口総数", "人口(男)", "人口(女)", "世帯数"])
        total = [sum(e[i] for e in entries) for i in range(1, 5)]
        rows.append([f"{ward}合計", *total])
        if breakdown:
            rows.append(["住民基本台帳", *total])
            rows.append(["外国人人口", 1, 1, 0, 1])
        for entry in entries:
            rows.append(list(entry))
    rows.append(["行政区", "人口総数", "人口(男)", "人口(女)", "世帯数"])
    rows.append(["中央区", 1, 1, 0, 1])
    return rows


def _town_a() -> dict[str, list]:
    return {ward: [(f"{ward[:1]}町 {i}丁目", 11 * i, 5 * i, 6 * i, 4 * i) for i in (1, 2)] for ward in WARDS}


def test_number_accepts_floats_text_and_blank_cells():
    assert _number(86805.0) == "86805"
    assert _number("1,866") == "1866"
    assert _number("１，２３４") == "1234"
    assert _number("") == ""
    assert _number(None) == ""
    assert _int("12") == 12
    assert _int(None) is None
    with pytest.raises(ValueError):
        _number("あ")
    with pytest.raises(ValueError):
        _number(1.5)
    with pytest.raises(TypeError):
        _number(True)


def test_town_name_removes_spaces_and_makes_digits_half_width_but_keeps_other_spellings():
    assert _town_name("稲荷町　１丁目") == "稲荷町1丁目"
    assert _town_name("花見川(１)") == "花見川(1)"
    assert _town_name("あすみが丘ケ\u3000") == "あすみが丘ケ"
    assert _town_name("亥鼻ヶ丘") == "亥鼻ヶ丘"
    with pytest.raises(ValueError):
        _town_name("\ue001町")


def test_sheet_names_give_the_month_end():
    assert _population_sheet_date("令和７年12月") == date(2025, 12, 31)
    assert _population_sheet_date("令和元年12月") == date(2019, 12, 31)
    assert _population_sheet_date("平成23年2月") == date(2011, 2, 28)
    assert _population_sheet_date("H22.9") == date(2010, 9, 30)
    assert _population_sheet_date("H4.9") == date(1992, 9, 30)
    assert _population_sheet_date("集計") is None
    assert _age_sheet_date("令和7年12月末", "https://x/01_tyu_tyo2025.xls") == date(2025, 12, 31)
    assert _age_sheet_date("令和5年", "https://x/tyu_tyo03.xls") == date(2023, 3, 31)
    assert _age_sheet_date("令和5年", "https://x/tyu_tyo12.xls") == date(2023, 12, 31)
    assert _age_sheet_date("令和5年", "https://x/01_tyu_tyo2025.xls") is None
    assert _age_sheet_date("平成5年", "https://x/tyu_tyo03.xls") == date(1993, 3, 31)


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    points = [date(2020, 3, 31), date(2020, 12, 31), date(2021, 3, 31), date(2021, 12, 31), date(2022, 6, 30), date(2022, 11, 30)]
    assert _select_points(points) == [date(2020, 3, 31), date(2020, 12, 31), date(2021, 12, 31), date(2022, 11, 30)]


def test_select_points_prefers_the_earlier_point_when_two_are_equally_near():
    points = [date(2019, 12, 31), date(2020, 1, 1), date(2020, 1, 2)]
    assert date(2020, 1, 1) in _select_points(points)
    points = [date(2019, 12, 31), date(2020, 1, 2)]
    assert _select_points(points)[0] == date(2019, 12, 31)


def test_select_points_drops_a_year_whose_nearest_point_is_over_183_days_away():
    assert _select_points([date(2000, 3, 31), date(2002, 3, 31)]) == [date(2000, 3, 31), date(2002, 3, 31)]


def test_parse_population_reads_the_layout_with_japanese_and_foreign_columns(tmp_path):
    as_of = date(2025, 12, 31)
    book = _book(tmp_path, "b.xlsx", {"令和7年12月": _population_b(as_of, _town_b())})
    rows = tp.parse_population(as_of, URL, book, "令和7年12月")
    assert len(rows) == 6 * 3
    first = rows[0]
    assert (first["row_type"], first["city_code"], first["street_address"], first["row_order"]) == ("区", "12101", "", 1)
    assert [r["row_order"] for r in rows] == list(range(1, 19))
    town = rows[1]
    assert town["street_address"] == "中町1丁目" and town["row_type"] == "町丁"
    assert (town["household_total"], town["population_male"], town["population_female"], town["population_total"]) == ("10", "6", "8", "14")
    assert town["source_url"] == URL and town["year"] == "2025" and town["as_of_date"] == "2025-12-31"
    assert {r["city_code"] for r in rows} == set(WARD_CODES.values())


def test_parse_population_reads_the_old_layout_and_skips_the_ward_breakdown_rows(tmp_path):
    as_of = date(2011, 12, 31)
    book = _book(tmp_path, "a.xlsx", {"平成23年12月": _population_a("平成２３年１２月末日現在", _town_a())})
    rows = parse_population(as_of, URL, book, "平成23年12月")
    towns = [r for r in rows if r["row_type"] == "町丁"]
    assert len(rows) == 18 and len(towns) == 12
    assert {r["street_address"] for r in towns if r["city_code"] == "12101"} == {"中町1丁目", "中町2丁目"}
    assert "住民基本台帳" not in {r["street_address"] for r in rows}
    ward = rows[0]
    assert (ward["household_total"], ward["population_total"], ward["population_male"], ward["population_female"]) == ("12", "33", "15", "18")


def test_parse_population_keeps_blank_cells_as_blank(tmp_path):
    towns = _town_a()
    towns["美浜区"][0] = ("美町 1丁目", 0, 0, 0, 0)
    towns["美浜区"][1] = ("美町 2丁目", 22, 10, 12, 8)
    sheet = _population_a("平成７年３月末日現在", towns)
    for row in sheet:
        if row[0] == "美町 1丁目":
            row[1:] = [0, None, None, None]
    sheet = [[v for v in row] for row in sheet]
    for row in sheet:
        if row[0] == "美浜区合計":
            row[1:] = [22, 10, 12, 8]
    book = _book(tmp_path, "a.xlsx", {"H7.3": sheet})
    rows = parse_population(date(1995, 3, 31), URL, book, "H7.3")
    blank = [r for r in rows if r["street_address"] == "美町1丁目"][0]
    assert blank["population_total"] == "0" and blank["household_total"] == "" and blank["population_male"] == ""


def test_parse_population_stops_on_a_wrong_date_a_missing_ward_or_an_unreadable_row(tmp_path):
    as_of = date(2025, 12, 31)
    book = _book(tmp_path, "b.xlsx", {"令和7年12月": _population_b(date(2025, 11, 30), _town_b())})
    with pytest.raises(ValueError, match="時点"):
        parse_population(as_of, URL, book, "令和7年12月")
    towns = _town_b()
    del towns["緑区"]
    book = _book(tmp_path, "c.xlsx", {"令和7年12月": _population_b(as_of, towns)})
    with pytest.raises(ValueError, match="区がそろいません"):
        parse_population(as_of, URL, book, "令和7年12月")
    sheet = _population_b(as_of, _town_b())
    sheet.insert(4, [None, None, 1, 1, 1, 1, 1, 4])
    book = _book(tmp_path, "d.xlsx", {"令和7年12月": sheet})
    with pytest.raises(ValueError, match="読めない行"):
        parse_population(as_of, URL, book, "令和7年12月")
    sheet = _population_b(as_of, _town_b())
    sheet[3][3] = None
    book = _book(tmp_path, "e.xlsx", {"令和7年12月": sheet})
    with pytest.raises(ValueError, match="空欄"):
        parse_population(as_of, URL, book, "令和7年12月")


def test_parse_population_stops_when_the_header_columns_are_missing(tmp_path):
    sheet = _population_b(date(2025, 12, 31), _town_b())
    sheet[2][3] = "日本人"
    book = _book(tmp_path, "b.xlsx", {"令和7年12月": sheet})
    with pytest.raises(ValueError, match="列の見出し"):
        parse_population(date(2025, 12, 31), URL, book, "令和7年12月")
    book = _book(tmp_path, "c.xlsx", {"令和7年12月": [["何か"]] * 3})
    with pytest.raises(ValueError, match="見出し"):
        parse_population(date(2025, 12, 31), URL, book, "令和7年12月")


def test_parse_population_stops_on_a_ward_breakdown_row_among_the_towns(tmp_path):
    towns = _town_a()
    sheet = _population_a("平成２３年１２月末日現在", towns, breakdown=False)
    index = [i for i, row in enumerate(sheet) if row[0] == "中町 2丁目"][0]
    sheet.insert(index, ["外国人人口", 1, 1, 0, 1])
    book = _book(tmp_path, "a.xlsx", {"平成23年12月": sheet})
    with pytest.raises(ValueError, match="内訳"):
        parse_population(date(2011, 12, 31), URL, book, "平成23年12月")


def test_parse_population_drops_only_the_listed_second_row_of_a_duplicated_town(tmp_path):
    as_of = date(2012, 12, 31)
    towns = _town_b(2)
    towns["若葉区"] = [("若松台3丁目", 10, 1, 1, 0, 0), ("若松台3丁目", 20, 2, 2, 0, 0)]
    sheet = _population_b(as_of, towns)
    for row in sheet:
        if row[0] == "若葉区合計":
            row[2:] = [10, 1, 1, 0, 0, 2]
    book = _book(tmp_path, "b.xlsx", {"平成24年12月": sheet})
    rows = parse_population(as_of, URL, book, "平成24年12月")
    kept = [r for r in rows if r["street_address"] == "若松台3丁目"]
    assert [r["household_total"] for r in kept] == ["10"]
    # 一覧にない重複は止まる
    book = _book(tmp_path, "c.xlsx", {"令和7年12月": _population_b(date(2025, 12, 31), {**_town_b(), "若葉区": towns["若葉区"]})})
    with pytest.raises(ValueError, match="2 行あります|が 2 行"):
        parse_population(date(2025, 12, 31), URL, book, "令和7年12月")
    # 一覧の町丁が 1 行しかない（原典が直った）ときも止まる
    single = {**_town_b(), "若葉区": [("若松台3丁目", 10, 1, 1, 0, 0)]}
    book = _book(tmp_path, "d.xlsx", {"平成24年12月": _population_b(as_of, single)})
    with pytest.raises(ValueError, match="1 行です"):
        parse_population(as_of, URL, book, "平成24年12月")


def _age_sheet(as_of_text: str, ward: str, towns: dict[str, tuple[list[int], list[int]]] | None, blank: tuple[str, ...] = ()) -> list[list]:
    """区の 1 つのシート。towns は 町丁名 -> (男の年齢別 101 個, 女の年齢別 101 個)。先頭に区の合計のブロックを足す。"""
    towns = towns or {}
    header = ["", "", "", "", "ＡＬＬ", "0-14", "15-64", "65-"] + [float(i) for i in range(100)] + ["100以上"]
    rows = [[as_of_text, as_of_text], header, ["", "", "町丁名"] + [""] * (len(header) - 3)]

    def block(name: str, male: list[int], female: list[int], hidden: bool) -> None:
        total = [m + f for m, f in zip(male, female)]
        for label, values, first in (("総数", total, True), ("男", male, False), ("女", female, False)):
            cells = [None] * 101 if hidden else values
            rows.append(["", ward if first else "", name if first else "", label, sum(values), 0, 0, 0] + cells)

    ward_male = [sum(v[0][i] for v in towns.values()) for i in range(101)]
    ward_female = [sum(v[1][i] for v in towns.values()) for i in range(101)]
    block("総数", ward_male, ward_female, False)
    for name, (male, female) in towns.items():
        block(name, male, female, name in blank)
    return rows


def _ages(seed: int) -> tuple[list[int], list[int]]:
    return [(seed + i) % 3 for i in range(101)], [(seed + 2 * i) % 3 + 1 for i in range(101)]


def _age_books(tmp_path: Path, as_of: date, towns_by_ward: dict[str, dict], text: str = "令和7年12月31日現在", blank: tuple[str, ...] = ()) -> list[tuple[str, _Book, str]]:
    sheets = []
    for k, (ward, towns) in enumerate(towns_by_ward.items()):
        book = _book(tmp_path, f"age{k}.xlsx", {"令和7年12月末": _age_sheet(text, ward, towns, blank)})
        sheets.append((f"https://example.test/documents/{k:02d}_x_tyo2025.xls", book, "令和7年12月末"))
    return sheets


def _towns_by_ward() -> dict[str, dict]:
    return {ward: {f"{ward[:1]}町{i}丁目": _ages(10 * k + i) for i in (1, 2)} for k, ward in enumerate(WARDS)}


def test_parse_age_makes_one_row_per_ward_or_town_and_age_with_the_source_url(tmp_path):
    as_of = date(2025, 12, 31)
    rows = parse_age(as_of, _age_books(tmp_path, as_of, _towns_by_ward()))
    assert len(rows) == 6 * 3 * 102
    first = rows[0]
    assert (first["row_type"], first["street_address"], first["age_group"], first["age_from"], first["age_to"]) == ("区", "", "総数", "", "")
    assert rows[1]["age_group"] == "0歳" and (rows[1]["age_from"], rows[1]["age_to"]) == ("0", "0")
    last = rows[101]
    assert (last["age_group"], last["age_from"], last["age_to"]) == ("100歳以上", "100", "")
    assert rows[102]["row_order"] == 2 and rows[102]["street_address"] == "中町1丁目" and rows[102]["row_type"] == "町丁"
    assert {r["row_order"] for r in rows[102:204]} == {2}
    assert rows[0]["source_url"].endswith("00_x_tyo2025.xls")
    town = [r for r in rows if r["street_address"] == "中町1丁目" and r["age_group"] == "5歳"][0]
    male, female = _ages(1)
    assert (town["population_male"], town["population_female"], town["population_total"]) == (str(male[5]), str(female[5]), str(male[5] + female[5]))


def test_parse_age_keeps_the_suppressed_town_with_blank_ages_and_its_total(tmp_path):
    as_of = date(2025, 12, 31)
    rows = parse_age(as_of, _age_books(tmp_path, as_of, _towns_by_ward(), blank=("中町2丁目",)))
    hidden = [r for r in rows if r["street_address"] == "中町2丁目"]
    assert [r["population_total"] for r in hidden if r["age_group"] == "7歳"] == [""]
    total = [r for r in hidden if r["age_group"] == "総数"][0]
    assert total["population_total"] != "" and total["population_male"] != ""


def test_parse_age_accepts_the_date_without_the_day_and_the_wrong_date_stops(tmp_path):
    as_of = date(1999, 3, 31)
    rows = parse_age(as_of, _age_books(tmp_path, as_of, _towns_by_ward(), text="平成11年3月31現在"))
    assert rows[0]["as_of_date"] == "1999-03-31"
    with pytest.raises(ValueError, match="時点"):
        parse_age(date(2025, 11, 30), _age_books(tmp_path, as_of, _towns_by_ward(), text="令和7年12月31日現在"))


def test_parse_age_stops_when_a_ward_is_missing_or_a_block_lacks_a_sex_row(tmp_path):
    as_of = date(2025, 12, 31)
    sheets = _age_books(tmp_path, as_of, _towns_by_ward())
    with pytest.raises(ValueError, match="区がそろいません"):
        parse_age(as_of, sheets[:5])
    with pytest.raises(ValueError, match="重なります"):
        parse_age(as_of, sheets[:5] + [sheets[0]])
    sheet = _age_sheet("令和7年12月31日現在", "中央区", {"中町1丁目": _ages(1)})
    del sheet[-1]
    book = _book(tmp_path, "x.xlsx", {"令和7年12月末": sheet})
    with pytest.raises(ValueError, match="そろいません|総数の行より前"):
        parse_age(as_of, [(AGE_URL, book, "令和7年12月末")] + sheets[1:])


def test_parse_age_stops_on_a_partly_blank_block_and_on_a_missing_age_column(tmp_path):
    as_of = date(2025, 12, 31)
    sheets = _age_books(tmp_path, as_of, _towns_by_ward())
    sheet = _age_sheet("令和7年12月31日現在", "中央区", {"中町1丁目": _ages(1)})
    sheet[4][20] = None
    book = _book(tmp_path, "y.xlsx", {"令和7年12月末": sheet})
    with pytest.raises(ValueError, match="一部だけ"):
        parse_age(as_of, [(AGE_URL, book, "令和7年12月末")] + sheets[1:])
    sheet = _age_sheet("令和7年12月31日現在", "中央区", {"中町1丁目": _ages(1)})
    sheet[1][50] = None
    book = _book(tmp_path, "z.xlsx", {"令和7年12月末": sheet})
    with pytest.raises(ValueError, match="年齢の列"):
        parse_age(as_of, [(AGE_URL, book, "令和7年12月末")] + sheets[1:])


def test_parse_age_drops_the_second_row_of_a_listed_duplicate_and_stops_on_other_duplicates(tmp_path, monkeypatch):
    as_of = date(2025, 12, 31)
    by_ward = _towns_by_ward()
    first_name = list(by_ward["若葉区"])[0]
    sheet = _age_sheet("令和7年12月31日現在", "若葉区", by_ward["若葉区"])
    clean = _age_books(tmp_path, as_of, by_ward)
    sheet = sheet + [list(r) for r in sheet[6:9]]  # 町丁 1 つ目のブロックをもう 1 度足す
    sheets = list(clean)
    sheets[3] = (sheets[3][0], _book(tmp_path, "w.xlsx", {"令和7年12月末": sheet}), "令和7年12月末")
    monkeypatch.setattr(tp, "AGE_DUPLICATES", {as_of: [("若葉区", first_name)]})
    rows = parse_age(as_of, sheets)
    assert len([r for r in rows if r["street_address"] == first_name and r["age_group"] == "総数"]) == 1
    monkeypatch.setattr(tp, "AGE_DUPLICATES", {})
    with pytest.raises(ValueError, match="2 行あります"):
        parse_age(as_of, sheets)
    monkeypatch.setattr(tp, "AGE_DUPLICATES", {as_of: [("若葉区", "無い町")]})
    with pytest.raises(ValueError, match="原典にありません"):
        parse_age(as_of, clean)


def test_parse_age_fixes_the_truncated_names_only_where_listed_and_stops_when_absent(tmp_path, monkeypatch):
    as_of = date(2025, 12, 31)
    monkeypatch.setattr(tp, "AGE_NAME_CORRECTIONS", {as_of: {("緑区", "おゆみ野中央1丁"): "おゆみ野中央1丁目"}})
    by_ward = _towns_by_ward()
    by_ward["緑区"] = {"おゆみ野中央1丁": _ages(1), "鎌取町": _ages(3)}
    rows = parse_age(as_of, _age_books(tmp_path, as_of, by_ward))
    names = {r["street_address"] for r in rows if r["city_code"] == "12105"}
    assert names >= {"おゆみ野中央1丁目", "鎌取町"}
    assert "おゆみ野中央1丁" not in names
    # 表の町丁が原典に無ければ止まる
    with pytest.raises(ValueError, match="対応表"):
        parse_age(as_of, _age_books(tmp_path, as_of, _towns_by_ward()))
    # 直した名前がすでに原典にあっても止まる
    by_ward["緑区"] = {"おゆみ野中央1丁": _ages(1), "おゆみ野中央1丁目": _ages(2)}
    with pytest.raises(ValueError, match="すでにあります"):
        parse_age(as_of, _age_books(tmp_path, as_of, by_ward))


def test_the_correction_tables_have_the_documented_points():
    table = tp.AGE_NAME_CORRECTIONS
    assert sorted(d.isoformat() for d in table if ("緑区", "おゆみ野中央1丁") in table[d]) == (
        [f"{y}-03-31" for y in range(2002, 2012)] + [f"{y}-12-31" for y in range(2012, 2017)]
    )
    assert sorted(d.isoformat() for d in table if ("緑区", "あすみが丘東1丁") in table[d]) == ["2011-03-31"] + [f"{y}-12-31" for y in range(2012, 2017)]
    assert table[date(2012, 12, 31)][("緑区", "おゆみ野中央9丁")] == "おゆみ野中央9丁目"
    assert ("緑区", "あすみが丘東5丁") in table[date(2011, 3, 31)] and ("緑区", "あすみが丘東6丁") not in table[date(2011, 3, 31)]


def test_sheet_points_stops_on_a_sheet_name_that_is_not_a_point(tmp_path):
    book = _book(tmp_path, "cho_zin2025.xlsx", {"令和7年12月": [[1]], "注意": [[1]]})
    path = book.path
    with pytest.raises(ValueError, match="シート名"):
        _sheet_points(["u"], {"u": (path, "cached")}, lambda name, url: _population_sheet_date(name))


def test_listing_takes_only_the_files_with_the_license_mark_and_stops_otherwise(monkeypatch):
    mark = "クリエイティブ・コモンズ表示4.0国際ライセンス"
    page = (
        f'<p class="opdata_license"><img src="a.png" alt="{mark}"><a href="documents/cho_zin2025.xlsx">令和7年</a></p>'
        f'<p class="opdata_license"><img src="a.png" alt="{mark}"><a href="documents/01_tyu_tyo2025.xls">中央区</a></p>'
    )
    monkeypatch.setattr(tp, "_text", lambda url: page)
    urls = [url for url, _ in _listing("https://example.test/a/b.html")]
    assert urls == ["https://example.test/a/documents/cho_zin2025.xlsx", "https://example.test/a/documents/01_tyu_tyo2025.xls"]
    monkeypatch.setattr(tp, "_text", lambda url: page.replace(mark, "別のライセンス", 1))
    with pytest.raises(RuntimeError, match="表示がありません"):
        _listing("https://example.test/a/b.html")
    monkeypatch.setattr(tp, "_text", lambda url: page + '<a href="documents/cho_zin2024.xlsx">x</a>')
    with pytest.raises(RuntimeError, match="ライセンスの表示が無い"):
        _listing("https://example.test/a/b.html")
    monkeypatch.setattr(tp, "_text", lambda url: page + '<a href="documents/other.xlsx">x</a>')
    assert len(_listing("https://example.test/a/b.html")) == 2


def test_ward_codes_are_the_six_wards_of_chiba_city():
    assert WARD_CODES == {"中央区": "12101", "花見川区": "12102", "稲毛区": "12103", "若葉区": "12104", "緑区": "12105", "美浜区": "12106"}
