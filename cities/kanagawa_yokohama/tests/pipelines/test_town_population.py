"""横浜市の町丁別の世帯数と人口（Excel）・年齢別人口（CSV）の取得処理のテスト。"""

import csv
import io
import json
from datetime import date

import openpyxl
import pytest
from pipelines.town_population import (
    CITY_CODE,
    ROW_CITY,
    ROW_SUB,
    ROW_TOWN,
    ROW_WARD,
    WARD_CODES,
    WARD_SLUGS,
    _age_group,
    _clean,
    _month_end,
    _number,
    _page_links,
    _parse_age,
    _parse_population,
    _select_age,
    _select_population,
    _stamp,
    _year_pages,
    download_town_population,
)

URL = "https://example.test/cp2011.xlsx"
WARDS = list(WARD_CODES)


def test_number_reads_cells_and_the_hidden_mark():
    assert _number(12.0) == 12
    assert _number("1,234 ") == 1234
    assert _number("") is None
    assert _number("         ") is None
    assert _number(None) is None
    # 原典が秘匿するセルは「X」
    assert _number("X") is None
    with pytest.raises(ValueError):
        _number("-")
    with pytest.raises(ValueError):
        _number(1.5)


def test_clean_normalizes_width_and_spaces():
    assert _clean("横浜市    ") == "横浜市"
    assert _clean("１丁目") == "1丁目"
    assert _clean(None) == ""


def test_age_group_reads_one_year_headings():
    assert _age_group("0歳") == ("0歳", 0, 0)
    assert _age_group("99歳") == ("99歳", 99, 99)
    assert _age_group("100歳以上") == ("100歳以上", 100, None)
    assert _age_group("120歳以上") == ("120歳以上", 120, None)
    assert _age_group("総数") is None
    assert _age_group("ﾌﾘｶﾞﾅ") is None


def test_stamp_reads_the_month_of_the_file_name():
    assert _stamp("https://example.test/r8cho.files/cp2611.xlsx") == ("cp", 2026, 11)
    assert _stamp("https://example.test/h10cho.files/cp9812.xlsx") == ("cp", 1998, 12)
    assert _stamp("https://example.test/h31cho-nen.files/tsurumi1909.csv") == ("tsurumi", 2019, 9)
    with pytest.raises(ValueError):
        _stamp("https://example.test/index.html")
    assert _month_end(2024, 2) == date(2024, 2, 29)


def test_links_of_the_index_and_the_year_pages():
    index = '<a href="/x/chocho/juki/r8cho.html">令和8年</a><a href="h31cho.html">2019</a><a href="/x/chocho/juki/index.html">一覧</a>'
    pages = _year_pages(index, "https://example.test/x/chocho/juki/index.html", "")
    assert pages == ["https://example.test/x/chocho/juki/r8cho.html", "https://example.test/x/chocho/juki/h31cho.html"]
    html = '<a href="r8cho.files/cp2611.xlsx">11月</a><a href="r8cho.files/cp2611.xlsx">11月</a><a href="a.pdf">x</a>'
    assert _page_links(html, pages[0], r"/cp\d{4}\.xlsx$") == ["https://example.test/x/chocho/juki/r8cho.files/cp2611.xlsx"]


def test_select_population_takes_december_of_each_year_and_the_latest_month_of_the_last_year():
    def link(year, month):
        return f"https://example.test/cp{year % 100:02d}{month:02d}.xlsx"

    links = [link(y, m) for y in range(1998, 2027) for m in range(1, 13) if (y, m) <= (2026, 11)]
    selected = _select_population(links)
    assert selected[0] == (1998, 12, link(1998, 12))
    assert selected[-2:] == [(2025, 12, link(2025, 12)), (2026, 11, link(2026, 11))]
    assert len(selected) == 29
    # 最新の年に 12 月末があれば、その年は 12 月末
    assert _select_population([*links, link(2026, 12)])[-1] == (2026, 12, link(2026, 12))


def test_select_population_stops_on_a_missing_december_or_two_links_for_a_month():
    with pytest.raises(ValueError, match="12月末"):
        _select_population(["https://e.test/cp0112.xlsx", "https://e.test/cp0312.xlsx"])
    with pytest.raises(ValueError, match="複数"):
        _select_population(["https://e.test/a/cp0112.xlsx", "https://e.test/b/cp0112.xlsx"])
    with pytest.raises(RuntimeError):
        _select_population([])


def _age_links(year, month, skip=()):
    return [f"https://example.test/{slug}{year % 100:02d}{month:02d}.csv" for slug in WARD_SLUGS if slug not in skip]


def test_select_age_takes_march_of_each_year_the_latest_point_and_falls_back_to_september():
    links = []
    for year in (2012, 2013, 2014):
        links += _age_links(year, 3, skip=("kohoku",) if year == 2013 else ()) + _age_links(year, 9)
    links += _age_links(2015, 3) + _age_links(2015, 9)
    selected = _select_age(links)
    # 2013 年の 3 月末は港北区が無いので 9 月末。最新の時点は 2015 年 9 月末
    assert [(y, m) for y, m, _ in selected] == [(2012, 3), (2013, 9), (2014, 3), (2015, 3), (2015, 9)]
    assert set(selected[0][2]) == set(WARD_CODES)
    # 3 月末も 9 月末もそろわない年は止める
    with pytest.raises(ValueError, match="2013年"):
        _select_age([u for u in links if not (u.endswith("1303.csv") or u.endswith("1309.csv"))] + _age_links(2013, 3, skip=("kohoku",)))
    with pytest.raises(RuntimeError):
        _select_age([])


# ---- 合成した Excel ----


HEADER = ["年", "月", "区", "町丁", None, "区名", "町丁名", "世帯数", "総数", "男", "女"]


def _population_rows(hidden_ward=None, year=8, month=11):
    """市の行、18 区の行、区ごとの重ねた区の行と町丁の行。鶴見区には、丁目のある町（栄町通）がある。"""
    rows = [HEADER, [year, month, None, "000", "00", "横浜市", None, 190, 380, 190, 190]]
    for index, ward in enumerate(WARDS):
        rows.append([year, month, f"{index:02d}", "000", "00", ward, None, 10, 20, 10, 10])
    for index, ward in enumerate(WARDS):
        rows.append([year, month, None, None, None, ward, ward, 10, 20, 10, 10])
        if ward == hidden_ward:
            rows.append([year, month, f"{index:02d}", "010", None, ward, "あ町", "X", "X", "X", "X"])
        else:
            rows.append([year, month, f"{index:02d}", "010", None, ward, "あ町", 6, 12, 6, 6])
        if ward == "鶴見区":
            rows.append([year, month, "00", "150", None, ward, "栄町通", 4, 8, 4, 4])
            rows.append([year, month, "00", "150", "01", ward, "１丁目", 1, 3, 2, 1])
            rows.append([year, month, "00", "150", "02", ward, "２丁目", 3, 5, 2, 3])
            rows.append([year, month, "00", "150", 0, ward, "未表示", 0, 0, 0, 0])
            rows.append([year, month, "00", "160", None, ward, "平安町", 1, 1, 1, 0])
            rows.append([year, month, "00", "160", 0, ward, "平安町未表示", 0, 0, 0, 0])
    return rows


def test_population_has_city_ward_town_and_chome_rows():
    as_of, records = _parse_population(_population_rows(hidden_ward="神奈川区"), URL, (2026, 11))

    assert as_of == date(2026, 11, 30)
    assert [r["row_order"] for r in records] == list(range(1, len(records) + 1))
    assert [(r["row_type"], r["city_code"], r["city_and_county"]) for r in records[:3]] == [
        (ROW_CITY, CITY_CODE, "横浜市"),
        (ROW_WARD, "14101", "鶴見区"),
        (ROW_WARD, "14102", "神奈川区"),
    ]
    assert sum(r["row_type"] == ROW_WARD for r in records) == 18
    # 区ごとの重ねた区の行（町丁名が区の名前）は読まない
    assert sum(r["row_type"] == ROW_TOWN and r["street_address"] == "鶴見区" for r in records) == 0
    # 丁目の行は親の町丁目の名前につなげ、全角を半角にする
    tsurumi = [r for r in records if r["city_code"] == "14101" and r["row_type"] != ROW_WARD]
    assert [(r["row_type"], r["street_address"]) for r in tsurumi] == [
        (ROW_TOWN, "あ町"),
        (ROW_TOWN, "栄町通"),
        (ROW_SUB, "栄町通1丁目"),
        (ROW_SUB, "栄町通2丁目"),
        (ROW_SUB, "栄町通未表示"),
        (ROW_TOWN, "平安町"),
        (ROW_SUB, "平安町未表示"),
    ]
    sub = tsurumi[2]
    assert (sub["household_total"], sub["population_total"], sub["population_male"], sub["population_female"]) == (1, 3, 2, 1)
    assert sub["source_url"] == URL
    # 秘匿（X）の町丁目の値は、世帯数・人口・男・女がすべて None
    hidden = next(r for r in records if r["city_code"] == "14102" and r["row_type"] == ROW_TOWN)
    assert (hidden["household_total"], hidden["population_total"], hidden["population_male"], hidden["population_female"]) == (None,) * 4
    # 1998 年の Excel のように、名前が空白で埋まり、枝番が文字のとき
    old = _population_rows(year=10, month=12)
    old[1][5], old[1][6] = "横浜市    ", "                    "
    as_of, _ = _parse_population(old, URL, (1998, 12))
    assert as_of == date(1998, 12, 31)


def test_population_stops_when_the_month_differs_or_a_ward_is_missing_or_the_ward_rows_differ():
    with pytest.raises(ValueError, match="リンクの年月"):
        _parse_population(_population_rows(), URL, (2026, 10))
    with pytest.raises(ValueError, match="リンクの年月"):
        _parse_population(_population_rows(year=7), URL, (2026, 11))

    # 1 行だけ月が違っても、最も多い年月を使う（原典の 2026 年 4 月の Excel に、月が 3 の行がある）
    rows = _population_rows()
    next(r for r in rows if r[6] == "あ町")[1] = 3
    as_of, _ = _parse_population(rows, URL, (2026, 11))
    assert as_of == date(2026, 11, 30)

    rows = [r for r in _population_rows() if r[5] != "栄区"]
    with pytest.raises(ValueError, match="18 区"):
        _parse_population(rows, URL, (2026, 11))

    rows = _population_rows()
    next(r for r in rows if r[5] == "西区" and r[6] == "西区")[8] = 21
    with pytest.raises(ValueError, match="重ねた行"):
        _parse_population(rows, URL, (2026, 11))

    rows = _population_rows()
    next(r for r in rows if r[6] == "２丁目")[3] = "999"  # 丁目の行の親が前の行にない
    with pytest.raises(ValueError, match="親"):
        _parse_population(rows, URL, (2026, 11))

    rows = _population_rows()
    rows[5][7] = "-"
    with pytest.raises(ValueError, match="数値"):
        _parse_population(rows, URL, (2026, 11))


# ---- 合成した CSV ----


def _age_text(ward="鶴見区", hidden_town=False, ages=("0歳", "1歳", "120歳以上")):
    """区の合計、町、町の下の丁目の行。1 つの名前に男と女の行が続く。末尾に注記。"""
    rows = [["町名", "ﾌﾘｶﾞﾅ", "性別", "総数", *ages]]

    def area(name, kana, male, female):
        rows.append([name, kana, "男", sum(male), *male])
        rows.append([name, kana, "女", sum(female), *female])

    area(f"{ward}合計", "ｺﾞｳｹｲ", [3, 2, 1], [2, 1, 0])
    if hidden_town:
        rows.append(["あ町", "ｱ", "男", "X", "X", "X", "X"])
        rows.append(["あ町", "ｱ", "女", "X", "X", "X", "X"])
    else:
        area("あ町", "ｱ", [3, 2, 1], [2, 1, 0])
    area("栄町通", "ｻｶｴ", [1, 0, 0], [1, 0, 0])
    area(" # 栄町通１丁目", "ｻｶｴ1", [1, 0, 0], [0, 0, 0])
    rows.append(["#はうち数を表しています。なお、住民基本台帳において字にあたる丁が記載されていないものは表示していません。", "", "", "", "", "", ""])
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(rows)
    return out.getvalue()


def test_age_has_ward_town_and_chome_rows_with_male_and_female_arrays():
    records = _parse_age(_age_text(), "鶴見区", URL, 10)

    assert [(r["row_order"], r["row_type"], r["street_address"]) for r in records] == [
        (11, ROW_WARD, None),
        (12, ROW_TOWN, "あ町"),
        (13, ROW_TOWN, "栄町通"),
        (14, ROW_SUB, "栄町通1丁目"),
    ]
    ward = records[0]
    assert (ward["city_code"], ward["city_and_county"], ward["source_url"]) == ("14101", "鶴見区", URL)
    assert ward["age_group"] == ["総数", "0歳", "1歳", "120歳以上"]
    assert ward["age_from"] == [None, 0, 1, 120]
    assert ward["age_to"] == [None, 0, 1, None]
    assert ward["age_male"] == [6, 3, 2, 1] and ward["age_female"] == [3, 2, 1, 0]
    # 男女別の人口は丁目の行にもある
    assert records[3]["age_male"] == [1, 1, 0, 0] and records[3]["age_female"] == [0, 0, 0, 0]


def test_age_hidden_town_has_none_in_every_cell():
    records = _parse_age(_age_text(hidden_town=True), "鶴見区", URL, 0)
    hidden = next(r for r in records if r["street_address"] == "あ町")
    assert hidden["age_male"] == [None] * 4 and hidden["age_female"] == [None] * 4


def test_age_stops_on_a_broken_file():
    text = _age_text()
    with pytest.raises(ValueError, match="区の合計"):
        _parse_age(text, "神奈川区", URL, 0)
    with pytest.raises(ValueError, match="男と女の行がそろいません"):
        _parse_age(text.replace(",女,", ",男,", 1), "鶴見区", URL, 0)
    with pytest.raises(ValueError, match="男の行に続かない"):
        _parse_age(text.replace(",男,", ",女,", 1), "鶴見区", URL, 0)
    with pytest.raises(ValueError, match="性別が読めません"):
        _parse_age(text.replace(",女,", ",計,", 1), "鶴見区", URL, 0)
    with pytest.raises(ValueError, match="見出し"):
        _parse_age(text.replace("性別", "性"), "鶴見区", URL, 0)


def test_download_writes_town_and_age_ndjson(tmp_path, monkeypatch):
    workbook = tmp_path / "cp2611.xlsx"
    book = openpyxl.Workbook()
    for row in _population_rows():
        book.active.append(row)
    book.save(workbook)
    xlsx_url = "https://example.test/chocho/juki/r8cho.files/cp2611.xlsx"
    csv_urls = {ward: f"https://example.test/chocho/nenrei/r8cho-nen.files/{slug}2609.csv" for slug, ward in WARD_SLUGS.items()}
    csv_by_url = {url: _age_text(ward).encode("cp932") for ward, url in csv_urls.items()}

    monkeypatch.setattr("pipelines.town_population._links_of", lambda index, suffix, pattern: [xlsx_url] if "juki" in index else list(csv_by_url))
    monkeypatch.setattr("pipelines.town_population._get", lambda target: workbook.read_bytes() if target == xlsx_url else csv_by_url[target])

    dest = tmp_path / "out"
    download_town_population(str(dest))

    towns = [json.loads(line) for line in (dest / "town_population.ndjson").read_text().splitlines()]
    ages = [json.loads(line) for line in (dest / "town_population_by_age.ndjson").read_text().splitlines()]
    assert len(towns) == 1 + 18 + 18 + 6 and len(ages) == 18 * 4
    assert towns[0]["as_of_date"] == "2026-11-30" and towns[0]["year"] == "2026" and towns[0]["row_type"] == ROW_CITY
    assert ages[0]["as_of_date"] == "2026-09-30" and ages[0]["source_url"] == csv_urls["鶴見区"]
    assert ages[0]["age_male"] == [6, 3, 2, 1]
    entries = [json.loads(line) for line in (dest / "source.ndjson").read_text().splitlines()]
    assert [(e["kind"], e["as_of_date"]) for e in entries] == [("population", "2026-11-30"), ("age", "2026-09-30")]
