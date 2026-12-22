"""吹田市「毎月末町丁別人口・世帯数」「町丁別・年齢別人口（5歳刻み）、世帯数」の取得処理のテスト。"""

import io
from datetime import date, datetime

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    LICENSE_SENTENCE,
    LICENSE_URL,
    _int,
    _page_links,
    _select_points,
    _town_name,
    age_files,
    parse_age,
    parse_population,
    population_files,
)

URL = "https://example.test/_res/x/_page_/001/005/432/a.xlsx"
PAGE = "https://example.test/shisei/p.html"
AS_OF = date(2024, 5, 31)


def _book(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


NOTICE = (
    "\n下記の「町丁」を秘匿処理しています。\n秘匿する町丁の基準。\n\u3000世帯数が「１～６」の町丁。\n"
    "\u3000\u3000\u3000「秘匿する町丁」\u3000 →\u3000「合算する町丁」\n\n"
    "\u3000\u3000\u3000\u3000山田丘\u3000\u3000\u3000\u3000\u3000 →\u3000\u3000千里万博公園"
)

# 町丁の名前 -> (総数, 男, 世帯数)。山田丘は秘匿（値は 0）
TOWNS = {
    "寿町１丁目": (30, 14, 12),
    "中の島町": (20, 9, 8),
    "千里万博公園": (12, 5, 6),
    "山田丘": (0, 0, 0),
}


def _population_rows(
    label="令和6年5月末現在",
    towns=None,
    notice=NOTICE,
    order=("漢字町名", "男", "女", "総数", "世帯数"),
    city_adjust=0,
    title="町丁別人口・世帯数",
) -> list[list]:
    towns = TOWNS if towns is None else towns
    values = {name: {"総数": t, "男": m, "女": t - m, "世帯数": h} for name, (t, m, h) in towns.items()}
    total = {key: sum(v[key] for v in values.values()) for key in ("総数", "男", "女", "世帯数")}
    total["総数"] += city_adjust
    rows = [[title, None, None, "人口・世帯数を秘匿している町丁があります。最後尾に詳細があります。", None]]
    rows.append([None, label, None, None, None])
    rows.append(list(order))
    for name, v in values.items():
        rows.append([name] + [v[key] for key in order[1:]])
    rows.append(["総計"] + [total[key] for key in order[1:]])
    rows.append([notice, None, None, None, None])
    return rows


def test_int_reads_whole_numbers_only():
    assert _int(12.0, "x") == 12
    assert _int(0, "x") == 0
    for bad in (1.5, -1, "あ", None, "", True):
        with pytest.raises(ValueError):
            _int(bad, "x")


def test_town_name_removes_spaces_and_makes_digits_half_width_but_keeps_other_spellings():
    assert _town_name("寿町　１丁目") == "寿町1丁目"
    assert _town_name("五月が丘東") == "五月が丘東"
    assert _town_name("鴛鴨町ヶ崎") == "鴛鴨町ヶ崎"
    with pytest.raises(ValueError):
        _town_name("寿町\ue6cd")
    with pytest.raises(ValueError):
        _town_name("a\x00b")


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    months = [date(2013, 1, 31), date(2013, 2, 28), date(2013, 12, 31), date(2014, 1, 31), date(2014, 12, 31), date(2015, 1, 31), date(2015, 6, 30)]
    assert _select_points(months) == [date(2013, 1, 31), date(2013, 12, 31), date(2014, 12, 31), date(2015, 6, 30)]


def test_select_points_prefers_the_march_end_to_the_previous_september_end():
    ages = [date(2012, 3, 31), date(2012, 9, 30), date(2013, 3, 31), date(2013, 9, 30)]
    assert _select_points(ages) == [date(2012, 3, 31), date(2013, 3, 31), date(2013, 9, 30)]


def test_select_points_prefers_the_earlier_point_when_two_are_equally_near():
    even = [date(2013, 12, 17), date(2014, 1, 16), date(2014, 8, 1)]
    assert _select_points(even) == [date(2013, 12, 17), date(2014, 8, 1)]


def test_select_points_drops_a_year_whose_nearest_point_is_over_183_days_away():
    points = [date(2011, 9, 30), date(2012, 3, 31)]
    assert _select_points(points) == [date(2012, 3, 31)]


# ---- ページ ----


SENTENCE_HTML = (
    f'この <strong>作品</strong> は <a href="{LICENSE_URL}">クリエイティブ・コモンズ 表示 4.0 国際 ライセンス</a>の下に提供されています。'
)


def _page(links: str) -> str:
    return (
        '<html><body><nav><a href="/x.html">menu</a></nav><div id="HONBUN">本文</div>'
        f"<h2>見出し</h2><p>{SENTENCE_HTML}</p>{links}</body></html>"
    )


def _link(label: str, name: str = "a.xlsx") -> str:
    return f'<p><a href="../../../_res/projects/default_project/_page_/001/005/432/{name}">{label}</a></p>'


def test_page_links_requires_the_license_sentence_before_every_link_and_the_license_link():
    links = _page_links(PAGE, _page(_link("平成25年（2013年）1月末～12月末 （Excel 293.5 KB）")))
    assert links == [("https://example.test/_res/projects/default_project/_page_/001/005/432/a.xlsx", "平成25年(2013年)1月末~12月末(Excel293.5KB)")]
    html = _page(_link("x"))
    with pytest.raises(RuntimeError, match="文がありません"):
        _page_links(PAGE, html.replace("提供されています", "提供しています"))
    with pytest.raises(RuntimeError, match="前にデータのリンク"):
        _page_links(PAGE, html.replace('<div id="HONBUN">本文</div>', '<div id="HONBUN">本文</div>' + _link("先")))
    with pytest.raises(RuntimeError, match="リンクがありません"):
        _page_links(PAGE, html.replace(LICENSE_URL, "https://example.test/other"))
    with pytest.raises(RuntimeError, match="本文"):
        _page_links(PAGE, html.replace('id="HONBUN"', ""))


def test_population_files_makes_month_ends_from_the_link_labels():
    html = _page(
        _link("平成31年（2019年）1月末～4月末 （Excel 113.0 KB）", "a.xls")
        + _link("令和元年（2019年）5月末～12月末 （Excel 87.0 KB）", "b.xlsx")
    )
    found = population_files(html, PAGE)
    assert found[date(2019, 4, 30)].endswith("a.xls")
    assert found[date(2019, 5, 31)].endswith("b.xlsx")
    assert len(found) == 12 and date(2019, 2, 28) in found


def test_population_files_stops_on_an_unreadable_label_a_wrong_year_a_duplicate_month_and_a_pdf():
    for label, name in [
        ("平成25年（2013年）1月末～12月末 （PDF 1 KB）", "a.pdf"),
        ("平成25年（2014年）1月末～12月末 （Excel 1 KB）", "a.xls"),
        ("平成25年（2013年）6月末～3月末 （Excel 1 KB）", "a.xls"),
        ("平成25年（2013年）1月 （Excel 1 KB）", "a.xls"),
    ]:
        with pytest.raises(RuntimeError):
            population_files(_page(_link(label, name)), PAGE)
    twice = _link("平成25年（2013年）1月末～6月末 （Excel 1 KB）") + _link("平成25年（2013年）6月末～12月末 （Excel 1 KB）", "b.xls")
    with pytest.raises(RuntimeError, match="複数"):
        population_files(_page(twice), PAGE)


def test_age_files_reads_excel_links_and_skips_pdf_links():
    html = _page(
        _link("平成23年（2011年）9月30日現在 （PDF 58.4 KB）", "a.pdf")
        + _link("平成23年（2011年）9月30日現在 （Excel 85.5 KB）", "a.xls")
        + _link("令和元年（2019年）9月30日現在 （Excel 101.0 KB）", "b.xls")
        + _link("平成31年（2019年）3月31日現在 （Excel 101.0 KB）", "c.xls")
    )
    found = age_files(html, PAGE)
    assert {k: v.rsplit("/", 1)[1] for k, v in found.items()} == {
        date(2011, 9, 30): "a.xls",
        date(2019, 9, 30): "b.xls",
        date(2019, 3, 31): "c.xls",
    }


def test_age_files_stops_on_a_day_that_is_not_a_month_end_a_mismatched_kind_and_a_duplicate():
    for label, name in [
        ("平成23年（2011年）9月29日現在 （Excel 1 KB）", "a.xls"),
        ("平成23年（2011年）9月30日現在 （Excel 1 KB）", "a.pdf"),
        ("平成23年（2012年）9月30日現在 （Excel 1 KB）", "a.xls"),
        ("平成23年9月30日現在", "a.xls"),
    ]:
        with pytest.raises(RuntimeError):
            age_files(_page(_link(label, name)), PAGE)
    twice = _link("平成23年（2011年）9月30日現在 （Excel 1 KB）") + _link("平成23年（2011年）9月30日現在 （Excel 1 KB）", "b.xls")
    with pytest.raises(RuntimeError, match="複数"):
        age_files(_page(twice), PAGE)


# ---- 町丁別人口・世帯数 ----


def test_parse_population_reads_the_city_total_then_the_towns_in_order():
    data = _book({"Ｒ6.5末": _population_rows()})
    rows = parse_population(URL, data, {AS_OF})[AS_OF]
    assert [(r["row_order"], r["row_type"], r["street_address"]) for r in rows] == [
        (1, "市", ""),
        (2, "町丁", "寿町1丁目"),
        (3, "町丁", "中の島町"),
        (4, "町丁", "千里万博公園"),
        (5, "町丁", "山田丘"),
    ]
    city, first = rows[0], rows[1]
    assert (city["household_total"], city["population_total"], city["population_male"], city["population_female"]) == ("26", "62", "28", "34")
    assert (first["household_total"], first["population_total"], first["population_male"], first["population_female"]) == ("12", "30", "14", "16")
    assert first["city_code"] == "27205" and first["city_and_county"] == "吹田市"
    assert first["year"] == "2024" and first["as_of_date"] == "2024-05-31" and first["source_url"] == URL
    assert rows[-1]["population_total"] == "0"  # 秘匿された町丁は原典のまま 0


def test_parse_population_reads_columns_by_the_header_in_either_order_and_the_old_title():
    old = _population_rows("平成24年5月末現在", title="町名別人口・世帯数", order=("漢字町名", "総数", "男", "女", "世帯数"))
    rows = parse_population(URL, _book({"H24.5.末": old}), {date(2012, 5, 31)})
    assert rows[date(2012, 5, 31)][1]["population_male"] == "14"
    assert rows[date(2012, 5, 31)][1]["population_total"] == "30"


def test_parse_population_picks_only_the_wanted_months_and_stops_on_a_missing_one():
    data = _book({"Ｒ6.4末": _population_rows("令和6年4月末現在"), "Ｒ6.5末": _population_rows()})
    assert set(parse_population(URL, data, {AS_OF})) == {AS_OF}
    with pytest.raises(ValueError, match="シートがありません"):
        parse_population(URL, data, {date(2024, 6, 30)})


def test_parse_population_stops_when_the_date_cell_or_the_sheet_name_differs_from_the_month():
    with pytest.raises(ValueError, match="日付のセル"):
        parse_population(URL, _book({"Ｒ6.5末": _population_rows("令和6年4月末現在")}), {AS_OF})
    with pytest.raises(ValueError, match="シート名"):
        parse_population(URL, _book({"五月": _population_rows()}), {AS_OF})
    with pytest.raises(ValueError, match="同じ月"):
        parse_population(URL, _book({"Ｒ6.5末": _population_rows(), "R6.5.末": _population_rows()}), {AS_OF})


def test_parse_population_reads_date_cells_and_stops_when_a_month_start_cell_is_not_listed():
    month_end = _population_rows()
    month_end[1][1] = date(2024, 5, 31)
    assert parse_population(URL, _book({"Ｒ6.5末": month_end}), {AS_OF})[AS_OF]
    month_start = _population_rows()
    month_start[1][1] = datetime(2024, 5, 1)
    with pytest.raises(ValueError, match="日付のセル"):
        parse_population(URL, _book({"Ｒ6.5末": month_start}), {AS_OF})


def test_parse_population_takes_a_month_start_date_cell_only_for_the_listed_point(monkeypatch):
    listed = date(2013, 1, 31)
    monkeypatch.setattr(tp, "MONTH_START_DATE_CELLS", {listed})
    rows = _population_rows("")
    rows[1][1] = date(2013, 1, 1)
    assert parse_population(URL, _book({"H25.1.末": rows}), {listed})[listed]
    rows[1][1] = date(2013, 1, 31)
    with pytest.raises(ValueError, match="日付のセル"):
        parse_population(URL, _book({"H25.1.末": rows}), {listed})
    rows[1][1] = date(2013, 1, 15)
    with pytest.raises(ValueError, match="日付のセル"):
        parse_population(URL, _book({"H25.1.末": rows}), {listed})


def test_parse_population_stops_when_the_city_total_differs_from_the_towns():
    with pytest.raises(ValueError, match="総計"):
        parse_population(URL, _book({"Ｒ6.5末": _population_rows(city_adjust=1)}), {AS_OF})


def test_parse_population_stops_on_a_bad_header_a_bad_value_and_a_sex_total_that_does_not_add_up():
    bad_header = _population_rows()
    bad_header[2][4] = "世帯"
    with pytest.raises(ValueError, match="見出し"):
        parse_population(URL, _book({"Ｒ6.5末": bad_header}), {AS_OF})
    blank = _population_rows()
    blank[3][1] = None
    with pytest.raises(ValueError, match="読めないセル"):
        parse_population(URL, _book({"Ｒ6.5末": blank}), {AS_OF})
    sex = _population_rows()
    sex[3][1] += 1
    with pytest.raises(ValueError, match="男 \\+ 女"):
        parse_population(URL, _book({"Ｒ6.5末": sex}), {AS_OF})
    title = _population_rows(title="人口")
    with pytest.raises(ValueError, match="題名"):
        parse_population(URL, _book({"Ｒ6.5末": title}), {AS_OF})


def test_parse_population_stops_on_a_duplicated_town_and_a_row_after_the_total():
    dup = _population_rows()
    dup.insert(4, list(dup[3]))
    with pytest.raises(ValueError):
        parse_population(URL, _book({"Ｒ6.5末": dup}), {AS_OF})
    after = _population_rows()
    after.append(["寿町２丁目", 1, 1, 0, 1])
    with pytest.raises(ValueError, match="総計の行のあと"):
        parse_population(URL, _book({"Ｒ6.5末": after}), {AS_OF})
    no_total = [r for r in _population_rows() if r[0] != "総計"]
    with pytest.raises(ValueError, match="総計"):
        parse_population(URL, _book({"Ｒ6.5末": no_total}), {AS_OF})


def test_parse_population_checks_the_suppression_notice():
    # 秘匿する町丁の行が 0 でない
    nonzero = {**TOWNS, "山田丘": (2, 1, 1)}
    with pytest.raises(ValueError, match="0 ではありません"):
        parse_population(URL, _book({"Ｒ6.5末": _population_rows(towns=nonzero)}), {AS_OF})
    # 秘匿の説明の町丁が行にない
    with pytest.raises(ValueError, match="行にありません"):
        parse_population(URL, _book({"Ｒ6.5末": _population_rows(notice=NOTICE.replace("山田丘", "山田岡"))}), {AS_OF})
    with pytest.raises(ValueError, match="行にありません"):
        parse_population(URL, _book({"Ｒ6.5末": _population_rows(notice=NOTICE.replace("千里万博公園", "千里公園"))}), {AS_OF})
    # 説明がない・対応が読めない
    with pytest.raises(ValueError, match="秘匿の説明"):
        parse_population(URL, _book({"Ｒ6.5末": _population_rows(notice="")}), {AS_OF})
    with pytest.raises(ValueError, match="対応が読めません"):
        parse_population(URL, _book({"Ｒ6.5末": _population_rows(notice="下記の「町丁」を秘匿処理しています。")}), {AS_OF})


def test_parse_population_keeps_a_zero_town_that_the_notice_does_not_list():
    towns = {**TOWNS, "芝田町": (0, 0, 0)}
    rows = parse_population(URL, _book({"Ｒ6.5末": _population_rows(towns=towns)}), {AS_OF})[AS_OF]
    assert rows[-1]["street_address"] == "芝田町" and rows[-1]["population_total"] == "0"


# ---- 町丁別・年齢別人口 ----

HEADERS = (
    ["町丁名", "世帯数", "人口総数", "年少人口", "0～4", "5～9", "10～14", "生産年齢人口"]
    + [f"{a}～{a + 4}" for a in range(15, 65, 5)]
    + ["老年人口"]
    + [f"{a}～{a + 4}" for a in range(65, 90, 5)]
    + ["90～"]
)


def _ages(seed: int) -> list[int]:
    return [(seed + k) % 7 for k in range(19)]


def _age_line(name, ages, households=10, layout="A", total=None, ratio="―"):
    """見出しの順（年少・生産年齢・老年人口の割合の列は無い）に並べた値。ages が None なら x の行。"""
    if ages is None:
        values = ["x"] * 19
        total = 5 if total is None else total
        young = prod = old = "x"
    else:
        values = list(ages)
        total = sum(ages) if total is None else total
        young, prod, old = sum(ages[0:3]), sum(ages[3:13]), sum(ages[13:19])
    line = [name, households, total, young] + values[0:3] + [prod] + values[3:13] + [old] + values[13:19]
    return ([1, 100] + line) if layout == "A" else line


def _age_rows(layout="A", towns=None, notes=(), city_total_adjust=0):
    towns = {"寿町１丁目": _ages(1), "中の島町": _ages(2), "山田丘": None} if towns is None else towns
    known = [a for a in towns.values() if a is not None]
    city = [sum(a[k] for a in known) for k in range(19)]
    city_line = _age_line("市内全域", city, households=99, layout=layout)
    city_line[2 if layout != "A" else 4] += city_total_adjust
    if layout == "A":
        city_line[:2] = [None, None]
        header = ["昇順", "コード順"] + HEADERS
        sub = [None, None, None, None, None, "（0～14）"] + [None] * 17
        rows = [header, sub, city_line]
    elif layout == "B":
        rows = [HEADERS, [None] * 3 + ["（0～14）"] + [None] * 16, city_line]
    else:
        rows = [
            [None, "住民基本台帳による町丁別・年齢（5歳刻み）別人口、世帯数"] + [None] * 18 + ["平成24年（2012年）3月31日現在"],
            HEADERS,
            [None] * 3 + ["（0～14）"] + [None] * 16,
            city_line,
        ]
    for k, (name, ages) in enumerate(towns.items(), 1):
        rows.append(_age_line(name, ages, layout=layout))
        if layout == "A":
            rows[-1][0] = k
    for note in notes:
        rows.append([note])
    rows.append([None])
    return rows


AGE_DATE = date(2024, 3, 31)


@pytest.mark.parametrize("layout,sheet", [("A", "R6.3月末"), ("B", "Ｈ27.3.末"), ("C", "H24.3")])
def test_parse_age_reads_the_three_layouts(layout, sheet):
    as_of = {"A": date(2024, 3, 31), "B": date(2015, 3, 31), "C": date(2012, 3, 31)}[layout]
    records = parse_age(as_of, URL, _book({sheet: _age_rows(layout)}))
    assert len(records) == 4 * 20
    first = [r for r in records if r["row_order"] == 2]
    assert [r["age_group"] for r in first[:4]] == ["総数", "0～4歳", "5～9歳", "10～14歳"]
    assert first[0]["row_type"] == "町丁" and first[0]["street_address"] == "寿町1丁目"
    assert first[0]["age_from"] == "" and first[0]["age_to"] == ""
    assert (first[1]["age_from"], first[1]["age_to"]) == ("0", "4")
    assert (first[-1]["age_group"], first[-1]["age_from"], first[-1]["age_to"]) == ("90歳以上", "90", "")
    assert sum(int(r["population_total"]) for r in first[1:]) == int(first[0]["population_total"])
    city = [r for r in records if r["row_order"] == 1]
    assert city[0]["row_type"] == "市" and city[0]["street_address"] == ""
    assert first[0]["year"] == str(as_of.year) and first[0]["as_of_date"] == as_of.isoformat()


def test_parse_age_makes_the_ages_of_a_suppressed_town_empty_and_keeps_its_total():
    records = parse_age(AGE_DATE, URL, _book({"R6.3月末": _age_rows()}))
    hidden = [r for r in records if r["street_address"] == "山田丘"]
    assert hidden[0]["age_group"] == "総数" and hidden[0]["population_total"] == "5"
    assert {r["population_total"] for r in hidden[1:]} == {""}
    assert len(hidden) == 20


def test_parse_age_stops_when_the_sheet_name_or_the_title_date_differs():
    with pytest.raises(ValueError, match="シート名"):
        parse_age(date(2024, 9, 30), URL, _book({"R6.3月末": _age_rows()}))
    with pytest.raises(ValueError, match="ファイルの日付"):
        parse_age(date(2012, 9, 30), URL, _book({"H24.9": _age_rows("C")}))
    with pytest.raises(ValueError, match="シートが 1 つではありません"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": _age_rows(), "R6.9月末": _age_rows()}))


def test_parse_age_stops_when_the_header_differs():
    rows = _age_rows()
    rows[0][5] = "人口"
    with pytest.raises(ValueError, match="見出し"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": rows}))
    with pytest.raises(ValueError, match="見出しの行"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": _age_rows()[1:]}))


def test_parse_age_stops_when_an_age_sum_or_a_band_differs():
    rows = _age_rows()
    rows[3][6] += 1  # 0〜4 歳が増える（総数と年少人口が合わなくなる）
    with pytest.raises(ValueError, match="年齢階級の和"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": rows}))
    rows = _age_rows()
    rows[3][5] += 1  # 年少人口だけ増える（階級と総数は合う）
    with pytest.raises(ValueError, match="年少人口"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": rows}))


def test_parse_age_stops_when_the_towns_do_not_add_up_to_the_city():
    with pytest.raises(ValueError, match="市内全域"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": _age_rows(city_total_adjust=1)}))

    # 町丁の 0〜4 歳・総数・年少人口をそろえて 1 増やす（町丁の行は整合し、市内全域の行と合わなくなる）
    rows = _age_rows()
    rows[3][4] += 1
    rows[3][5] += 1
    rows[3][6] += 1
    with pytest.raises(ValueError, match="町丁の総数の和"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": rows}))


def test_parse_age_stops_when_the_suppressed_row_mixes_a_number_or_a_town_is_in_the_wrong_place():
    rows = _age_rows()
    rows[-2][8] = 1  # 山田丘の 0〜4 歳だけ数値
    with pytest.raises(ValueError, match="混ざっています"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": rows}))
    rows = _age_rows()
    rows.insert(2, rows.pop(3))  # 市内全域の行より前に町丁の行
    with pytest.raises(ValueError, match="市内全域"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": rows}))


def test_parse_age_stops_on_a_duplicated_town_and_a_town_after_a_note():
    dup = _age_rows(towns={"寿町１丁目": _ages(1), "寿町1丁目": _ages(1)})
    with pytest.raises(ValueError, match="重複"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": dup}))
    notes = _age_rows(notes=["＊世帯数が1～６であるため、合算して表記しています。"])
    assert parse_age(AGE_DATE, URL, _book({"R6.3月末": notes}))
    after = _age_rows(notes=["＊注"])
    after.insert(-1, _age_line("中の島町2", _ages(3), layout="A"))
    with pytest.raises(ValueError, match="注記のあと"):
        parse_age(AGE_DATE, URL, _book({"R6.3月末": after}))


# ---- 取得 ----


def test_fetcher_retries_a_truncated_download_and_reuses_an_old_cached_file(tmp_path, monkeypatch):
    import http.client

    good = b"PK\x03\x04" + b"0" * 10
    calls = []

    def fake_get(url):
        calls.append(url)
        if len(calls) < 3:
            raise http.client.IncompleteRead(b"x", 10)
        return good

    monkeypatch.setattr(tp, "_get", fake_get)
    monkeypatch.setattr(tp.time, "sleep", lambda seconds: None)
    fetcher = tp._Fetcher(tmp_path, 2025)
    url = "https://example.test/_res/projects/default_project/_page_/001/005/432/a.xlsx"
    path, status = fetcher.get(2026, url)
    assert (status, len(calls)) == ("downloaded", 3)
    assert path.read_bytes() == good
    assert path.name == "001_005_432_a.xlsx"
    # 同じ実行の 2 回目と、古い年のキャッシュは取得し直さない
    assert fetcher.get(2026, url)[1] == "cached"
    older = tp._Fetcher(tmp_path, 2025)
    assert older.get(2020, url)[1] == "cached"
    assert len(calls) == 3
    assert tp._Fetcher(tmp_path, 2025).get(2025, url)[1] == "downloaded"


def test_check_file_rejects_a_file_that_is_not_excel(tmp_path):
    path = tmp_path / "a.xlsx"
    path.write_bytes(b"<html>")
    with pytest.raises(OSError, match="Excel"):
        tp._check_file(path, "https://example.test/a.xlsx")
    path.write_bytes(b"PK\x03\x04rest")
    tp._check_file(path, "https://example.test/a.xlsx")
    with pytest.raises(OSError):
        tp._check_file(path, "https://example.test/a.xls")
