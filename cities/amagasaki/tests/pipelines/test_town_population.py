"""尼崎市「尼崎市の人口（町丁・年齢別世帯数及び人口［3月末データ］）」の取得処理のテスト。"""

from datetime import date
from pathlib import Path

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    AREA_SHEETS,
    NAME_FIXES,
    STRAY_ROWS,
    _cell,
    _license_ok,
    _page_number,
    _select_points,
    _town_name,
    build_all,
    build_records,
    parse_sheet,
    parse_workbook,
    split_names,
    workbook_url,
    year_pages,
)

AS_OF = date(2026, 3, 31)
HEADER = ["町(丁）", "世帯数", "総数", "男", "女", "0～4", "5～9", *[f"{low}～{low + 4}" for low in range(10, 75, 5)], "75以上"]
TITLES = {"中央": "全市・中央地区", "小田": "小田地区", "大庄": "大庄地区", "立花": "立花地区", "武庫": "武庫地区", "園田": "園田地区"}
SHEET_OF = {area: sheet for sheet, area in AREA_SHEETS.items()}


def _values(total, household=None, male=None, first=0):
    """世帯数・総数・男・女と、5 歳階級 16 列（最初の階級が first、残りは 0 で、最後の階級で総数に合わせる）。"""
    male = total // 2 if male is None else male
    ages = [first] + [0] * 14 + [total - first]
    return [household if household is not None else total // 2, total, male, total - male, *ages]


def _row(name, *values):
    return [name, *values]


def _sheet_rows(area, rows, as_of="令和８年３月３１日", title=None):
    return [
        [None, " 町（丁）別・年齢別（５歳）世帯数及び人口"],
        [],
        [f"（１）\u3000{title or TITLES[area]}", None, None, None, f"\u3000(住民基本台帳人口\u3000{as_of}現在)"],
        HEADER,
        [],
        *rows,
    ]


TOWNS = {
    "中央": [_row("北城内\u3000\u3000\u3000", *_values(300, first=10)), _row("東本町\u3000１丁目\u3000\u3000", *_values(150, first=5)), _row("東初島町\u3000", *["x"] * 20)],
    "小田": [_row("神崎町", *_values(1000)), _row("大物町\u3000１丁目(1)", *_values(260)), [], ["(1)\u3000１丁目の一部は、中央地区である。"]],
    "大庄": [_row("蓬川町", *_values(400))],
    "立花": [_row("名神町\u3000１丁目", *_values(600)), _row("水堂町\u3000４丁目", *_values(40))],
    "武庫": [_row("水堂町\u3000４丁目", *_values(900))],
    "園田": [_row("南清水", *_values(700))],
}


def _sum(rows):
    """町丁の行（秘匿は x）の和の行。"""
    totals = [0] * 20
    for row in rows:
        if row and isinstance(row[0], str) and len(row) == 21 and row[1] != "x":
            totals = [t + v for t, v in zip(totals, row[1:], strict=True)]
    return totals


def _area_rows(area, towns=None):
    towns = TOWNS[area] if towns is None else towns
    totals = _sum(towns)
    return [_row(f"{area}地区合計", *totals), [], *towns]


def _city_rows(towns_by_area):
    totals = [sum(_sum(rows)[i] for rows in towns_by_area.values()) for i in range(20)]
    return [_row("全市総数", *totals), []]


def _workbook(path: Path, towns=None, as_of="令和８年３月３１日", extra_sheets=(), skip=(), title_of=None) -> Path:
    towns = {**TOWNS, **(towns or {})}
    book = openpyxl.Workbook()
    book.active.title = "表紙・目次"
    book.create_sheet("比較")
    for sheet, area in AREA_SHEETS.items():
        if area in skip:
            continue
        rows = _area_rows(area, towns[area])
        if area == "中央":
            rows = _city_rows(towns) + rows
        ws = book.create_sheet(sheet)
        for row in _sheet_rows(area, rows, as_of, (title_of or {}).get(area)):
            ws.append(row)
    for name in extra_sheets:
        book.create_sheet(name)
    book.save(path)
    return path


def _central(rows=None, **kwargs):
    rows = _city_rows(TOWNS) + _area_rows("中央", rows) if rows is not None else _city_rows(TOWNS) + _area_rows("中央")
    return _sheet_rows("中央", rows, **kwargs)


# ---- ページ ----


INDEX = """
<a href="/op_data/1000916/1001324/1001341/1043689.html">令和8年尼崎市の人口（町丁・年齢別世帯数及び人口［3月末データ］）</a>
<a href="1038070.html">令和6年尼崎市の人口（町丁・年齢別世帯数及び人口）[3月末データ]</a>
<a href="1001428.html">平成28年 尼崎市の人口（町丁・年齢別世帯数及び人口）〔3月末データ〕</a>
<a href="1001427.html">平成28年 尼崎市の人口（3月末・9月末）[CSV形式]</a>
<a href="1001432.html">平成25年 尼崎市の人口（町丁・年齢別世帯数及び人口）〔3月末データ〕</a>
<a href="1001434.html">平成24年 尼崎市の人口（町丁・年齢別世帯数及び人口）〔3月末データ〕</a>
<a href="1001435.html">平成23年 尼崎市の人口（町丁別・地区別・年齢別）〔3月末データ〕</a>
"""


def test_year_pages_lists_the_year_pages_from_the_first_year():
    pages = year_pages(INDEX)
    assert list(pages) == [2013, 2016, 2024, 2026]
    assert pages[2026] == "https://www.city.amagasaki.hyogo.jp/op_data/1000916/1001324/1001341/1043689.html"
    assert pages[2013].endswith("/1001341/1001432.html")


def test_year_pages_reads_the_first_year_of_reiwa_as_a_number():
    pages = year_pages('<a href="a.html">令和元年尼崎市の人口（町丁・年齢別世帯数及び人口）〔3月末データ〕</a>')
    assert list(pages) == [2019]


def test_year_pages_stops_on_two_pages_for_one_year_or_a_month_other_than_march():
    twice = INDEX + '<a href="x.html">令和8年尼崎市の人口（町丁・年齢別世帯数及び人口［3月末データ］）</a>'
    with pytest.raises(RuntimeError, match="複数"):
        year_pages(twice)
    with pytest.raises(RuntimeError, match="3 月末"):
        year_pages('<a href="x.html">令和8年尼崎市の人口（町丁・年齢別世帯数及び人口［9月末データ］）</a>')
    with pytest.raises(RuntimeError, match="年のページがありません"):
        year_pages("<a href='x.html'>尼崎市の人口</a>")


LICENSE = (
    '<p class="license"><a href="http://creativecommons.org/licenses/by/4.0/deed.ja" rel="license"><img alt="x"></a><br>\n'
    'この <span href="http://purl.org/dc/dcmitype/Dataset">作品</span> は '
    '<a href="http://creativecommons.org/licenses/by/4.0/deed.ja" rel="license">クリエイティブ・コモンズ 表示 4.0 国際 ライセンスの下に提供されています。</a>\n</p>'
)
FILES = (
    '<li><a href="../../../../_res/a/6.1.xlsx">町（丁）別・年齢別（5歳）世帯数及び人口 （Excel 167.9KB）</a></li>'
    '<li><a href="../../../../_res/a/6.2.xlsx">地区・年齢（各歳）別人口 （Excel 82.6KB）</a></li>'
    '<li><a href="../../../../_res/a/6.4.pdf">町（丁）別・年齢別（5歳）世帯数及び人口 （PDF 324.0KB）</a></li>'
)
PAGE = "https://www.city.amagasaki.hyogo.jp/op_data/1000916/1001324/1001341/1043689.html"


def test_license_needs_the_cc_by_paragraph():
    assert _license_ok(LICENSE)
    assert not _license_ok("<p>ライセンスの段落が無い</p>")
    assert not _license_ok(LICENSE.replace("by/4.0", "by-nc/4.0"))
    assert not _license_ok(LICENSE.replace("表示 4.0", "表示-非営利 4.0"))
    assert not _license_ok(LICENSE.replace("の下に提供されています。", "の下に提供されています。（一部を除く）"))


def test_workbook_url_picks_the_excel_of_the_town_table_and_resolves_it():
    assert workbook_url(PAGE, LICENSE + FILES) == "https://www.city.amagasaki.hyogo.jp/_res/a/6.1.xlsx"


def test_workbook_url_stops_without_the_license_or_with_no_or_two_files():
    with pytest.raises(RuntimeError, match="ライセンス"):
        workbook_url(PAGE, FILES)
    with pytest.raises(RuntimeError, match="1 つではありません"):
        workbook_url(PAGE, LICENSE + "<li><a href='x.pdf'>町（丁）別・年齢別（5歳）世帯数及び人口</a></li>")
    with pytest.raises(RuntimeError, match="1 つではありません"):
        workbook_url(PAGE, LICENSE + FILES + FILES)


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    points = [date(2013, 3, 31), date(2014, 3, 31), date(2014, 9, 30), date(2015, 3, 31)]
    # 2014-09-30 は 2015-01-01 から 93 日、2015-03-31 は 89 日で、3 月末が近い。
    assert _select_points(points) == [date(2013, 3, 31), date(2014, 3, 31), date(2015, 3, 31)]
    # 1 月 1 日から 183 日を超える時点は、最新の時点でなければ選ばない
    assert _select_points([date(2013, 3, 31), date(2015, 3, 31)]) == [date(2013, 3, 31), date(2015, 3, 31)]
    assert _select_points([date(2013, 3, 31), date(2013, 9, 30), date(2014, 3, 31)]) == [date(2013, 3, 31), date(2014, 3, 31)]


def test_select_points_prefers_the_earlier_point_when_two_are_equally_near():
    # 2005-01-01 から 183 日: 2004-07-02 と 2005-07-03 は同じ近さ
    assert _select_points([date(2004, 7, 2), date(2005, 7, 3)])[0] == date(2004, 7, 2)


# ---- セルと名前 ----


def test_cell_reads_numbers_and_the_suppression_mark():
    assert _cell(229.0, AS_OF, "x") == 229
    assert _cell(0, AS_OF, "x") == 0
    assert _cell("x", AS_OF, "x") is None
    assert _cell(" X ", AS_OF, "x") is None
    for bad in ("", None, 1.5, -1, True, "あ", "…"):
        with pytest.raises(ValueError):
            _cell(bad, AS_OF, "x")


def test_cell_reads_the_dash_as_zero_only_at_the_point_that_writes_zero_that_way():
    assert _cell("-", date(2025, 3, 31), "x") == 0
    with pytest.raises(ValueError):
        _cell("-", AS_OF, "x")


def test_town_name_removes_spaces_and_note_marks_and_makes_digits_half_width():
    assert _town_name("北城内\u3000\u3000\u3000") == ("北城内", None)
    assert _town_name("東本町\u3000１丁目\u3000\u3000") == ("東本町1丁目", None)
    assert _town_name("大物町\u3000１丁目(1)") == ("大物町1丁目", "1")
    assert _town_name("南武庫之荘\u3000２丁目 (11)") == ("南武庫之荘2丁目", "11")
    assert _town_name("南武庫之荘１０丁目(16)\u3000") == ("南武庫之荘10丁目", "16")
    assert _town_name("※築地北浜\u3000２") == ("築地北浜2", "※")
    for bad in ("\ue001町", "\u3000", "(1)"):
        with pytest.raises(ValueError):
            _town_name(bad)


def test_page_number_rows_are_only_a_number_or_two():
    assert _page_number([20.0, "", "", "", "", "", "", "", "", "", 21.0])
    assert _page_number(["2", None, None, 3])
    assert not _page_number(["北城内", 1, 2])
    assert not _page_number([20, 1, 2, 3])


# ---- シート ----


def _parse(rows, area="中央", as_of=AS_OF, sheet="町字別全市・中央", used=None):
    return parse_sheet(rows, area, as_of, sheet, "x", used)


def test_parse_sheet_reads_the_city_district_and_town_rows():
    block = _parse(_central())
    assert block["city"]["population_total"] == sum(_sum(rows)[1] for rows in TOWNS.values())
    assert block["district"]["name"] == "中央地区"
    assert block["district"]["household_total"] == 150 + 75
    assert [t["name"] for t in block["towns"]] == ["北城内", "東本町1丁目", "東初島町"]
    assert block["towns"][0]["ages"][0] == 10 and block["towns"][0]["ages"][-1] == 290 and len(block["towns"][0]["ages"]) == 16
    # 秘匿（すべて x）は、どの値も None
    assert block["towns"][2]["population_total"] is None and block["towns"][2]["ages"] == [None] * 16


def test_parse_sheet_reads_a_district_sheet_without_the_city_row():
    rows = _sheet_rows("小田", _area_rows("小田"))
    block = _parse(rows, "小田", sheet="小田")
    assert block["city"] is None
    assert [t["name"] for t in block["towns"]] == ["神崎町", "大物町1丁目"]


def test_parse_sheet_stops_when_the_point_title_or_header_differs():
    with pytest.raises(ValueError, match="集計時点"):
        _parse(_central(as_of="令和７年３月３１日"))
    with pytest.raises(ValueError, match="見出しが"):
        _parse(_central(title="小田地区"))
    rows = _central()
    rows[3] = [*HEADER[:5], "5歳未満", *HEADER[6:]]
    with pytest.raises(ValueError, match="見出しが想定と違います"):
        _parse(rows)


def test_parse_sheet_mixes_suppressed_and_zero_only_at_the_dash_point():
    row = _row("西高洲町", "x", "x", "x", "-", "-", "-", *["x"] * 14)
    rows = [
        [None, "t"],
        [],
        ["（１）\u3000全市・中央地区", None, None, None, "\u3000(住民基本台帳人口\u3000令和７年３月３１日現在)"],
        HEADER,
        [],
        _row("全市総数", *_values(100)),
        _row("中央地区合計", *_values(100)),
        row,
        _row("北城内", *_values(100)),
    ]
    block = _parse(rows, as_of=date(2025, 3, 31))
    assert block["towns"][0]["population_female"] == 0 and block["towns"][0]["population_total"] is None
    assert block["towns"][0]["ages"][:2] == [0, 0] and block["towns"][0]["ages"][2] is None
    # 「-」は 2025 年 3 月末だけ
    rows[2][4] = "\u3000(住民基本台帳人口\u3000令和８年３月３１日現在)"
    with pytest.raises(ValueError, match="読めないセル"):
        _parse(rows)


def test_parse_sheet_stops_on_a_total_row_that_is_suppressed_or_misplaced():
    rows = _central()
    rows[5] = _row("全市総数", *["x"] * 20)
    with pytest.raises(ValueError, match="秘匿"):
        _parse(rows)
    with pytest.raises(ValueError, match="先頭にありません"):
        _parse(_central([_row("全市総数", *_values(5))]))
    with pytest.raises(ValueError, match="先頭にありません"):
        _parse(_sheet_rows("中央", _city_rows(TOWNS) + _area_rows("小田")), "中央")
    with pytest.raises(ValueError, match="地区の合計の行の前に"):
        _parse(_sheet_rows("小田", [_row("神崎町", *_values(1))]), "小田", sheet="小田")


def test_parse_sheet_stops_on_a_duplicate_name_within_a_district():
    with pytest.raises(ValueError, match="重複"):
        _parse(_central([_row("北城内", *_values(1)), _row("北城内\u3000", *_values(2))]))


def test_parse_sheet_needs_a_note_for_a_marked_town():
    rows = _sheet_rows("小田", _area_rows("小田", [_row("大物町\u3000１丁目(7)", *_values(260))]))
    with pytest.raises(ValueError, match="注記の無い番号"):
        _parse(rows, "小田", sheet="小田")
    # 「※」の印は、「※　旧の住居表示です。」の注記がある行と対になる
    towns = [_row("※築地北浜\u3000２", *["x"] * 20), [], ["※\u3000旧の住居表示です。"]]
    block = _parse(_central(towns))
    assert block["towns"][0]["name"] == "築地北浜2"


def test_parse_sheet_stops_on_a_row_with_no_values_that_is_not_a_note():
    with pytest.raises(ValueError, match="注記ではありません"):
        _parse(_central([_row("北城内", *_values(300)), ["勝手な行"]]))


def test_parse_sheet_stops_on_a_value_beyond_the_table_or_mixed_with_text():
    rows = _central()
    rows[5] = [*rows[5], None, "余分"]
    with pytest.raises(ValueError, match="表の右に値"):
        _parse(rows)
    rows = _central([_row("北城内", *_values(300))])
    rows[-1][20] = "あ"
    with pytest.raises(ValueError, match="読めないセル"):
        _parse(rows)


def test_parse_sheet_skips_page_numbers():
    towns = [_row("北城内", *_values(300)), [20.0, *[""] * 9, 21.0], _row("東本町\u3000１丁目", *_values(150))]
    block = _parse(_central(towns))
    assert [t["name"] for t in block["towns"]] == ["北城内", "東本町1丁目"]


def test_parse_sheet_stops_on_a_row_without_a_name_unless_it_is_in_the_table():
    nameless = [None, *_values(77)]
    with pytest.raises(ValueError, match="名前の無い行が読めません"):
        _parse(_central([_row("北城内", *_values(300)), nameless]))


def test_stray_rows_are_skipped_only_at_the_point_sheet_row_and_values_in_the_table(monkeypatch):
    rows = _central([_row("北城内", *_values(300)), [None, 5, 6]])
    index = len(rows) - 1
    key = (AS_OF, "町字別全市・中央", index)
    monkeypatch.setitem(STRAY_ROWS, key, {1: 5, 2: 6})
    used = set()
    block = _parse(rows, used=used)
    assert [t["name"] for t in block["towns"]] == ["北城内"]
    assert used == {key}
    # 値が違えば止まる
    rows[index] = [None, 5, 7]
    with pytest.raises(ValueError, match="名前の無い行が読めません"):
        _parse(rows)
    # 時点が違えば止まる
    monkeypatch.delitem(STRAY_ROWS, key)
    monkeypatch.setitem(STRAY_ROWS, (date(2025, 3, 31), "町字別全市・中央", index), {1: 5, 2: 7})
    with pytest.raises(ValueError, match="名前の無い行が読めません"):
        _parse(rows)


def test_a_nameless_town_is_named_only_at_the_point_sheet_row_and_values_in_the_table(monkeypatch):
    towns = [_row("北城内", *_values(300)), [None, *_values(80)]]
    rows = _central(towns)
    index = len(rows) - 1
    monkeypatch.setitem(NAME_FIXES, (AS_OF, "町字別全市・中央", index), ("東本町3丁目", 40, 80))
    used = set()
    block = _parse(rows, used=used)
    assert [t["name"] for t in block["towns"]] == ["北城内", "東本町3丁目"]
    assert used == {(AS_OF, "町字別全市・中央", index)}
    monkeypatch.setitem(NAME_FIXES, (AS_OF, "町字別全市・中央", index), ("東本町3丁目", 41, 80))
    with pytest.raises(ValueError, match="値が想定と違います"):
        _parse(rows)


def test_the_fixes_of_the_source_are_for_the_points_and_rows_of_the_source():
    assert set(NAME_FIXES) == {(date(2015, 3, 31), "武庫", 20), (date(2015, 3, 31), "武庫", 49)}
    assert {key[0].year for key in STRAY_ROWS} == set(range(2013, 2024))


# ---- Excel ----


def test_parse_workbook_reads_the_six_districts(tmp_path):
    book = parse_workbook(_workbook(tmp_path / "a.xlsx"), AS_OF, "x")
    assert book["city"]["population_total"] == sum(_sum(rows)[1] for rows in TOWNS.values())
    assert [area for area, _, _ in book["districts"]] == ["中央", "小田", "大庄", "立花", "武庫", "園田"]
    assert split_names([book], frozenset({"水堂町4丁目"})) == {"水堂町4丁目"}


def test_parse_workbook_stops_on_an_unknown_or_missing_sheet(tmp_path):
    with pytest.raises(ValueError, match="想定していないシート"):
        parse_workbook(_workbook(tmp_path / "a.xlsx", extra_sheets=["新しい地区"]), AS_OF, "x")
    with pytest.raises(ValueError, match="そろっていません"):
        parse_workbook(_workbook(tmp_path / "b.xlsx", skip=["園田"]), AS_OF, "x")


def test_parse_workbook_accepts_the_cover_and_the_back_cover_and_a_padded_sheet_name(tmp_path):
    path = _workbook(tmp_path / "a.xlsx", extra_sheets=["裏表紙 "])
    assert len(parse_workbook(path, AS_OF, "x")["districts"]) == 6


def test_build_records_names_the_towns_that_are_in_several_districts(tmp_path):
    book = parse_workbook(_workbook(tmp_path / "a.xlsx"), AS_OF, "x")
    population, age = build_records(AS_OF, book, "https://example/a.xlsx", split_names([book], frozenset({"水堂町4丁目"})))
    assert [r["row_type"] for r in population[:3]] == ["市", "地区", "町丁"]
    assert population[0]["street_address"] == "" and population[1]["street_address"] == "中央地区"
    names = [r["street_address"] for r in population if r["row_type"] == "町丁"]
    assert "水堂町4丁目（立花地区）" in names and "水堂町4丁目（武庫地区）" in names and "水堂町4丁目" not in names
    assert "大物町1丁目" in names and len(names) == len(set(names))
    assert {r["city_code"] for r in population} == {"28202"} and {r["city_and_county"] for r in population} == {"尼崎市"}
    assert [r["row_order"] for r in population] == list(range(1, len(population) + 1))
    assert {r["source_url"] for r in population} == {"https://example/a.xlsx"} and {r["year"] for r in population} == {"2026"}
    # 秘匿された町丁の列は空欄（NULL）
    hidden = next(r for r in population if r["street_address"] == "東初島町")
    assert [hidden[k] for k in ("household_total", "population_total", "population_male", "population_female")] == [""] * 4
    # 年齢別: 1 行 17 行（総数と 16 階級）。row_order は同じ行で同じ
    assert len(age) == 17 * len(population)
    first = [r for r in age if r["row_order"] == 3]
    assert [r["age_group"] for r in first] == ["総数", "0～4歳", "5～9歳", *[f"{low}～{low + 4}歳" for low in range(10, 75, 5)], "75歳以上"]
    assert [(r["age_from"], r["age_to"]) for r in first][:3] == [("", ""), ("0", "4"), ("5", "9")]
    assert (first[-1]["age_from"], first[-1]["age_to"]) == ("75", "")
    assert first[0]["population_total"] == "300" and first[1]["population_total"] == "10"
    assert all(r["population_total"] == "" for r in age if r["street_address"] == "東初島町")


def test_split_names_keeps_the_table_and_stops_on_a_new_split_town(tmp_path):
    one = parse_workbook(_workbook(tmp_path / "a.xlsx"), AS_OF, "x")
    only_one_part = parse_workbook(_workbook(tmp_path / "b.xlsx", towns={"武庫": [_row("常吉\u3000１丁目", *_values(10))]}), AS_OF, "x")
    known = frozenset({"水堂町4丁目"})
    # 1 つの地区にしか無い時点でも、表の名前には地区の名前を付ける（名前が時点で変わらない）
    assert split_names([only_one_part], known) == {"水堂町4丁目"}
    _, age = build_records(AS_OF, only_one_part, "u", split_names([only_one_part], known))
    assert "水堂町4丁目（立花地区）" in {r["street_address"] for r in age}
    with pytest.raises(RuntimeError, match="SPLIT_TOWNS"):
        split_names([one], frozenset())


def test_build_all_stops_when_a_fix_of_the_source_has_no_target_left(tmp_path, monkeypatch):
    path = _workbook(tmp_path / "a.xlsx")
    monkeypatch.setitem(NAME_FIXES, (AS_OF, "小田", 99), ("存在しない町", 1, 1))
    with pytest.raises(RuntimeError, match="対象が無くなった"):
        build_all({AS_OF: ("https://example/a.xlsx", path)})


def test_build_all_returns_the_rows_of_every_point(tmp_path):
    files = {
        date(2025, 3, 31): ("https://example/a.xlsx", _workbook(tmp_path / "a.xlsx", as_of="令和７年３月３１日")),
        AS_OF: ("https://example/b.xlsx", _workbook(tmp_path / "b.xlsx")),
    }
    rows, age_rows, counts = build_all(files)
    assert counts == {date(2025, 3, 31): 17, AS_OF: 17}
    assert len(rows) == 34 and len(age_rows) == 34 * 17
    assert {r["source_url"] for r in rows} == {"https://example/a.xlsx", "https://example/b.xlsx"}
    assert tp._KEYS == list(rows[0])
