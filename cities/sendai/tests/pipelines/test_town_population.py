"""仙台市の町丁目別の世帯数と人口・年齢別人口（Excel）の取得処理のテスト。"""

import json
from datetime import date

import openpyxl
import pytest
from pipelines import town_population
from pipelines.town_population import (
    CITY_CODE,
    ROW_CITY,
    ROW_SUB,
    ROW_TOWN,
    ROW_WARD,
    WARD_CODES,
    _age_group,
    _clean,
    _era_date,
    _links,
    _number,
    _parse_workbook,
    _select_points,
    download_town_population,
)

URL = "https://example.test/file.xlsx"
WARDS = list(WARD_CODES)
MARK = '<img src="/by.png" alt="クリエイティブ・コモンズ表示4.0国際ライセンス" />'


def test_number_reads_cells_and_the_hidden_marks():
    assert _number(12.0) == 12
    assert _number("1,234 ") == 1234
    assert _number("１２") == 12
    assert _number("-") == 0
    assert _number("") is None
    assert _number(None) is None
    for hidden in ("x", "ｘ", "×"):
        assert _number(hidden) is None
    with pytest.raises(ValueError):
        _number("○")
    with pytest.raises(ValueError):
        _number(1.5)


def test_clean_normalizes_width_and_spaces():
    assert _clean("赤坂１丁目 　") == "赤坂1丁目"
    assert _clean("青 葉 区（合計）") == "青葉区(合計)"


def test_era_date_reads_japanese_eras_and_full_width_digits():
    assert _era_date("令和8年1月1日現在（エクセル：3,511KB）") == date(2026, 1, 1)
    assert _era_date("令和元年10月1日現在") == date(2019, 10, 1)
    assert _era_date("平成２２年４月１日現在") == date(2010, 4, 1)
    assert _era_date("平成元年10月1日現在") == date(1989, 10, 1)
    assert _era_date("年齢別人口") is None


def test_age_group_reads_one_year_and_five_year_headings():
    assert _age_group("0歳") == ("0歳", 0, 0)
    assert _age_group("20～24歳") == ("20～24歳", 20, 24)
    assert _age_group("２０～２４歳") == ("20～24歳", 20, 24)
    assert _age_group("100歳以上") == ("100歳以上", 100, None)
    # 100 歳からの 1 歳ごとの列は「100歳以上」にそろえる
    assert _age_group("105歳") == ("100歳以上", 100, None)
    assert _age_group("（再掲）0～4歳") is None
    assert _age_group("町名") is None


def link(name: str, text: str, mark: str = MARK) -> str:
    return f'<a href="/jinko/documents/{name}.xlsx" class="icon_excel">{mark}{text}</a>'


def test_links_reads_dates_and_requires_the_license_mark():
    html = link("a", "令和8年1月1日現在（エクセル：1KB）") + link("b", "令和7年10月1日現在") + '<a href="/other.pdf">令和1年</a>'
    found = _links(html, "https://example.test/jinko/page.html")
    assert found == {
        date(2025, 10, 1): "https://example.test/jinko/documents/b.xlsx",
        date(2026, 1, 1): "https://example.test/jinko/documents/a.xlsx",
    }
    with pytest.raises(ValueError, match="CC BY 4.0"):
        _links(link("c", "令和8年4月1日現在", mark=""), "https://example.test/")
    with pytest.raises(ValueError, match="複数"):
        _links(link("a", "令和8年1月1日現在") + link("b", "令和8年1月1日現在"), "https://example.test/")
    with pytest.raises(ValueError, match="日付"):
        _links(link("a", "最新"), "https://example.test/")
    with pytest.raises(RuntimeError):
        _links("<p>なし</p>", "https://example.test/")


def test_select_points_takes_the_nearest_to_january_first_and_the_latest():
    pages = {d: d.isoformat() for d in (
        date(2014, 4, 1), date(2014, 10, 1), date(2015, 4, 1), date(2015, 10, 1),
        date(2016, 1, 1), date(2016, 4, 1), date(2017, 1, 1), date(2017, 4, 1),
    )}
    # 2015 年は 2015-04-01（90 日）が 2014-10-01（92 日）より近い。2018 年は 183 日より離れるので取らず、最新の 2017-04-01 だけ入る
    assert list(_select_points(pages)) == [
        date(2014, 4, 1), date(2015, 4, 1), date(2016, 1, 1), date(2017, 1, 1), date(2017, 4, 1)
    ]
    # 1 月 1 日からの日数が同じ（91 日）ときは早いほう
    tie = {date(2000, 10, 2): "a", date(2001, 4, 2): "b", date(2003, 1, 1): "c"}
    assert list(_select_points(tie)) == [date(2000, 10, 2), date(2003, 1, 1)]
    assert (date(2001, 1, 1) - date(2000, 10, 2)).days == (date(2001, 4, 2) - date(2001, 1, 1)).days == 91
    # 183 日より離れた年は取らない
    far = {date(2000, 1, 1): "a", date(2002, 7, 20): "b"}
    assert list(_select_points(far)) == [date(2000, 1, 1), date(2002, 7, 20)]


# ---- Excel の読み取り ----

AGES = ["0歳", "1歳"]


def build(towns_by_ward, date_text="令和8年1月1日現在", total_rows=None, tails=None):
    """区ごとの町の行（[名前, 世帯数, 0歳の男, 0歳の女]）から、先頭のシートと区のシート 15 枚を作る。"""
    sheets = []
    ward_values = {}
    ward_sheets = []
    for ward in WARDS:
        towns = towns_by_ward[ward]
        counted = [t for t in towns if "字" not in t[0] or t[0].endswith("(大字計)")]
        household = sum(t[1] for t in counted)
        male0 = sum(t[2] for t in counted)
        female0 = sum(t[3] for t in counted)
        ward_values[ward] = (household, male0, female0)
        for kind, label in (("total", "合計"), ("male", "男性"), ("female", "女性")):
            rows = []
            for name, hh, m, f in towns:
                if kind == "total":
                    rows.append([name, hh, m + f + 2, m + f, 2])
                elif kind == "male":
                    rows.append([name, None, m + 1, m, 1])
                else:
                    rows.append([name, None, f + 1, f, 1])
            if kind == "total":
                total = ["合計", household, male0 + female0 + 2, male0 + female0, 2]
            elif kind == "male":
                total = ["合計", None, male0 + 1, male0, 1]
            else:
                total = ["合計", None, female0 + 1, female0, 1]
            if total_rows and (ward, kind) in total_rows:
                total = total_rows[(ward, kind)]
            rows = [[date_text], ["町名", "世帯数", "人口総数", *AGES]] + rows + [total] + (tails or {}).get((ward, kind), [])
            ward_sheets.append((f"{ward}（{label}）", rows))
    # 先頭のシートの男・女の 1 歳は、町の行の男・女が 1 人ずつなので 1 人。区に町が複数あっても区の 1 歳は 1 人
    overview = [[date_text], ["区名", "男女別", "世帯数", "人口総数", *AGES]]
    city_hh = city_m = city_f = 0
    for ward in WARDS:
        household, male0, female0 = ward_values[ward]
        overview += [
            [ward, "合計", household, male0 + female0 + 2, male0 + female0, 2],
            [ward, "男", 0, male0 + 1, male0, 1],
            [ward, "女", 0, female0 + 1, female0, 1],
        ]
        city_hh, city_m, city_f = city_hh + household, city_m + male0, city_f + female0
    overview += [
        ["仙台市計", "合計", city_hh, city_m + city_f + 10, city_m + city_f, 10],
        ["仙台市計", "男", 0, city_m + 5, city_m, 5],
        ["仙台市計", "女", 0, city_f + 5, city_f, 5],
    ]
    sheets.append(("行政区別・男女別", overview))
    sheets.extend(ward_sheets)
    return sheets


def simple_towns():
    return {ward: [["赤坂1丁目", 10, 6, 4], ["青葉町", 20, 7, 3]] for ward in WARDS}


def test_parse_workbook_builds_city_ward_and_town_rows():
    as_of, rows = _parse_workbook(build(simple_towns()), URL, date(2026, 1, 1), "f.xlsx")
    assert as_of == date(2026, 1, 1)
    assert [r["row_type"] for r in rows[:4]] == [ROW_CITY, ROW_WARD, ROW_TOWN, ROW_TOWN]
    assert len(rows) == 1 + 5 * 3
    city, ward, town = rows[0], rows[1], rows[2]
    assert (city["city_code"], city["city_and_county"], city["street_address"]) == (CITY_CODE, "仙台市", None)
    assert (ward["city_code"], ward["city_and_county"], ward["household_total"]) == ("04101", "青葉区", 30)
    assert (town["street_address"], town["household_total"], town["population_total"]) == ("赤坂1丁目", 10, 12)
    assert (town["population_male"], town["population_female"], town["source_url"]) == (7, 5, URL)
    assert town["age_group"] == ["総数", "0歳", "1歳"]
    assert town["age_from"] == [None, 0, 1]
    assert town["age_to"] == [None, 0, 1]
    assert town["age_total"] == [12, 10, 2]
    assert [r["row_order"] for r in rows] == list(range(1, len(rows) + 1))
    # 区の行の合計は、町の行の和
    assert sum(r["household_total"] for r in rows if r["city_code"] == "04101" and r["row_type"] == ROW_TOWN) == ward["household_total"]


def test_parse_workbook_puts_children_after_the_parent_wherever_the_source_lists_them():
    towns = simple_towns()
    # 子が親の前、後ろ、離れた位置にあり、ヶとケの表記が違う（大字の合計の行は「(大字計)」）
    towns["青葉区"] = [
        ["熊ケ根字石積", 3, 1, 1],
        ["熊ヶ根(大字計)", 8, 3, 3],
        ["熊ヶ根字町", 5, 2, 2],
        ["秋保町湯向", 4, 1, 1],
        ["秋保町馬場字中", 2, 1, 0],
        ["秋保町馬場字下", 1, 0, 1],
        ["青葉町", 20, 7, 3],
        ["秋保町馬場(大字計)", 3, 1, 1],
    ]
    _, rows = _parse_workbook(build(towns), URL, date(2026, 1, 1), "f.xlsx")
    ward = [r for r in rows if r["city_code"] == "04101"]
    assert [(r["row_type"], r["street_address"]) for r in ward[1:]] == [
        (ROW_TOWN, "熊ヶ根"),
        (ROW_SUB, "熊ケ根字石積"),
        (ROW_SUB, "熊ヶ根字町"),
        (ROW_TOWN, "秋保町湯向"),
        (ROW_TOWN, "青葉町"),
        (ROW_TOWN, "秋保町馬場"),
        (ROW_SUB, "秋保町馬場字中"),
        (ROW_SUB, "秋保町馬場字下"),
    ]
    parent = next(r for r in ward if r["street_address"] == "熊ヶ根")
    children = [r for r in ward if r["row_type"] == ROW_SUB and r["street_address"].startswith("熊")]
    assert parent["household_total"] == sum(r["household_total"] for r in children)


def test_parse_workbook_keeps_the_suffix_only_when_the_names_collide():
    towns = simple_towns()
    towns["若林区"] = [["蒲町", 7, 2, 2], ["蒲町字東", 3, 1, 1], ["蒲町(大字計)", 3, 1, 1]]
    _, rows = _parse_workbook(build(towns), URL, date(2026, 1, 1), "f.xlsx")
    ward = [r for r in rows if r["city_code"] == "04103"]
    assert [r["street_address"] for r in ward[1:]] == ["蒲町", "蒲町(大字計)", "蒲町字東"]


def test_parse_workbook_marks_suppressed_ages_as_null_but_keeps_the_total():
    towns = simple_towns()
    sheets = build(towns)
    # 2010 年からの秘匿: 世帯数と総数は載せ、年齢階級が x
    for name, rows in sheets[1:]:
        if name.startswith("青葉区"):
            rows[2][3:] = ["x", "x"]
    _, rows = _parse_workbook(sheets, URL, date(2026, 1, 1), "f.xlsx")
    town = next(r for r in rows if r["street_address"] == "赤坂1丁目" and r["city_code"] == "04101")
    assert town["population_total"] == 12 and town["household_total"] == 10
    assert town["age_total"] == [12, None, None]
    # 区の行の階級は先頭のシートの値で、秘匿の町丁目の人数も含む
    assert next(r for r in rows if r["row_type"] == ROW_WARD)["age_total"][1:] == [20, 2]


def test_parse_workbook_stops_on_a_date_that_differs_from_the_link():
    with pytest.raises(ValueError, match="時点"):
        _parse_workbook(build(simple_towns(), date_text="令和7年10月1日現在"), URL, date(2026, 1, 1), "f.xlsx")


def test_parse_workbook_stops_when_a_ward_total_differs_from_the_overview():
    bad = {("青葉区", "total"): ["合計", 30, 99, 99, 0]}
    with pytest.raises(ValueError, match="先頭のシート"):
        _parse_workbook(build(simple_towns(), total_rows=bad), URL, date(2026, 1, 1), "f.xlsx")


def test_parse_workbook_stops_on_a_row_without_a_name():
    sheets = build(simple_towns())
    sheets[1][1].insert(3, [None, 5, 5, 3, 2])
    with pytest.raises(ValueError, match="名前が無い行"):
        _parse_workbook(sheets, URL, date(2026, 1, 1), "f.xlsx")


def test_parse_workbook_ignores_zero_rows_after_the_total_row_but_not_values():
    pad = {("太白区", "total"): [[0, 0, 0, 0, 0]] * 3}
    _, rows = _parse_workbook(build(simple_towns(), tails=pad), URL, date(2026, 1, 1), "f.xlsx")
    assert len(rows) == 16
    with pytest.raises(ValueError, match="区の合計の行の後ろ"):
        _parse_workbook(build(simple_towns(), tails={("太白区", "total"): [["余り", 1, 1, 1, 0]]}), URL, date(2026, 1, 1), "f.xlsx")


def test_parse_workbook_stops_when_a_ward_sheet_is_missing():
    sheets = [s for s in build(simple_towns()) if not s[0].startswith("泉区（女")]
    with pytest.raises(ValueError, match="そろいません"):
        _parse_workbook(sheets, URL, date(2026, 1, 1), "f.xlsx")


def test_parse_workbook_stops_when_the_sexes_have_different_towns():
    sheets = build(simple_towns())
    for name, rows in sheets[1:]:
        if name == "青葉区（男性）":
            rows.pop(2)
    with pytest.raises(ValueError, match="町丁目の行の数"):
        _parse_workbook(sheets, URL, date(2026, 1, 1), "f.xlsx")


def test_parse_workbook_reads_the_marks_of_merged_suppression():
    """秘匿合算の印は、名前に付く形（「赤坂1丁目※1」）と、別の列にある形（見出しが 2 行の古い年）がある。人口が x の行は NULL。"""
    sheets = build(simple_towns())
    for name, rows in sheets[1:]:
        if name.startswith("青葉区"):
            rows[2][0] = "赤坂1丁目※1"
            rows[2][2:] = ["x", "x", "x"]
            rows[3][0] = "青葉町＠1"
    _, rows = _parse_workbook(sheets, URL, date(2026, 1, 1), "f.xlsx")
    towns = [r for r in rows if r["city_code"] == "04101" and r["row_type"] == ROW_TOWN]
    assert [t["street_address"] for t in towns] == ["赤坂1丁目", "青葉町"]
    assert (towns[0]["household_total"], towns[0]["population_total"], towns[0]["age_total"]) == (10, None, [None, None, None])

    old = []
    for name, rows in build(simple_towns()):
        if name == "行政区別・男女別":
            old.append((name, rows))
            continue
        new = [rows[0], ["行政区", "町名", "秘匿合算", "世帯数", "総数", "0歳", "1歳"]]
        for r in rows[2:]:
            new.append([name[:3], r[0], "*1" if r[0] == "赤坂1丁目" else None, *r[1:]])
        old.append((name, new))
    for name, rows in old:
        if name.startswith("青葉区") and rows is not old[0][1]:
            rows[2][4:] = ["x", "x", "x"]
    as_of, rows = _parse_workbook(old, URL, date(2026, 1, 1), "old.xlsx")
    town = next(r for r in rows if r["city_code"] == "04101" and r["street_address"] == "赤坂1丁目")
    assert as_of == date(2026, 1, 1) and len(rows) == 16
    assert (town["household_total"], town["population_total"]) == (10, None)


# ---- 取得 ----


def write_excel(path, sheets):
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in sheets:
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)


def test_download_writes_ndjson_for_the_selected_dates(tmp_path, monkeypatch):
    html = link("age_each_r0704", "令和7年4月1日現在（エクセル：1KB）") + link("age_each_r0801", "令和8年1月1日現在（エクセル：1KB）") + link("age_each_r0707", "令和7年7月1日現在")

    def fake_get(url: str) -> bytes:
        assert url == town_population.PAGE_URL
        return html.encode()

    fetched = []

    def fake_fetch(cache, url, refresh):
        fetched.append(url.rsplit("/", 1)[-1])
        path = cache / url.rsplit("/", 1)[-1]
        write_excel(path, build(simple_towns(), date_text="令和8年1月1日現在" if "r0801" in url else "令和7年4月1日現在"))
        return path, "downloaded"

    monkeypatch.setattr(town_population, "_get", fake_get)
    monkeypatch.setattr(town_population, "_fetch", fake_fetch)
    dest = tmp_path / "town_population"
    download_town_population(str(dest))
    towns = [json.loads(line) for line in (dest / "town_population.ndjson").read_text().splitlines()]
    ages = [json.loads(line) for line in (dest / "town_population_by_age.ndjson").read_text().splitlines()]
    source = [json.loads(line) for line in (dest / "source.ndjson").read_text().splitlines()]
    # 2025 年は 2025-04-01（90 日）、2026 年は 2026-01-01。1 年に 1 時点なので 2025-07-01 は取り込まない
    assert fetched == ["age_each_r0704.xlsx", "age_each_r0801.xlsx"]
    assert [(s["as_of_date"], s["row_count"], s["status"]) for s in source] == [("2025-04-01", 16, "downloaded"), ("2026-01-01", 16, "downloaded")]
    assert {t["year"] for t in towns} == {"2025", "2026"} and len(towns) == len(ages) == 32
    assert towns[0]["row_type"] == ROW_CITY and "age_total" not in towns[0]
    assert ages[0]["age_group"] == ["総数", "0歳", "1歳"] and ages[0]["as_of_date"] == "2025-04-01"


# ---- _match（男・女シートの名前の対応） ----


def _arranged(names):
    return [({"name": n}, ROW_TOWN, n) for n in names]


def _other(names):
    rows = {}
    seen = {}
    for n in names:
        key = town_population._key(n)
        rows[(key, seen.get(key, 0))] = {"name": n}
        seen[key] = seen.get(key, 0) + 1
    return rows


def test_match_pairs_rows_by_name_and_occurrence():
    arranged = _arranged(["赤坂", "青葉", "赤坂"])
    other = _other(["青葉", "赤坂", "赤坂"])
    other[("赤坂", 0)]["v"], other[("赤坂", 1)]["v"] = 1, 2
    got = town_population._match(arranged, other, "f")
    assert [r["name"] for r in got] == ["赤坂", "青葉", "赤坂"]
    assert [r.get("v") for r in got] == [1, None, 2]


def test_match_pairs_a_single_misspelled_name_with_the_total_sheet_name(caplog):
    arranged = _arranged(["西田中", "青葉町", "赤坂"])
    got = town_population._match(arranged, _other(["青葉町", "西中田", "赤坂"]), "f")
    # 総数シートの順（西田中の位置）に、名前の違う「西中田」の行が来る
    assert [r["name"] for r in got] == ["西中田", "青葉町", "赤坂"]
    assert "西田中" in caplog.text and "西中田" in caplog.text


def test_match_pairs_two_misspelled_names_in_order_of_appearance():
    arranged = _arranged(["甲", "乙", "丙"])
    got = town_population._match(arranged, _other(["丙", "乙2", "甲2"]), "f")
    # 名前の違う行が 2 行あるときも止まらず、出てくる順（甲→乙2、乙→甲2）に対応させる。呼び出し側が男女の和で確かめる
    assert [r["name"] for r in got] == ["乙2", "甲2", "丙"]


def test_match_stops_when_the_row_counts_differ():
    with pytest.raises(ValueError, match="町丁目の行の数"):
        town_population._match(_arranged(["甲", "乙"]), _other(["甲"]), "f")
