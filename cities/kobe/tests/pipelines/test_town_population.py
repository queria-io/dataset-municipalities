"""神戸市の町丁目別の世帯数と人口・年齢別人口（Excel）の取得処理のテスト。"""

import json
from datetime import date

import openpyxl
import pytest
from pipelines.town_population import (
    CITY_CODE,
    ROW_BRANCH,
    ROW_CITY,
    ROW_MAIN,
    ROW_TOWN,
    ROW_WARD,
    WARD_CODES,
    _age_group,
    _clean,
    _era_date,
    _links,
    _number,
    _parse_workbook,
    _select,
    download_town_population,
)

URL = "https://example.test/file.xlsx"
WARDS = list(WARD_CODES)


def test_number_reads_cells_and_the_hidden_marks():
    assert _number(12.0) == 12
    assert _number("1,234 ") == 1234
    assert _number("１２") == 12
    assert _number("") is None
    assert _number(None) is None
    # 2021 年からは、原典が秘匿する町丁目のセルが「↑」。2012〜2020 年は空欄
    assert _number("↑") is None
    with pytest.raises(ValueError):
        _number("x")
    with pytest.raises(ValueError):
        _number(1.5)


def test_clean_normalizes_width_and_spaces():
    assert _clean("魚崎北町１丁目                    ") == "魚崎北町1丁目"
    assert _clean("北　須　磨") == "北須磨"


def test_era_date_reads_the_headings_of_every_year():
    assert _era_date("町別・男女別・世帯数・５歳階級人口統計（平成１３年１２月３１日現在）") == date(2001, 12, 31)
    assert _era_date("町別・男女別・世帯数・５歳階級人口統計（平成18年12月31現在）") == date(2006, 12, 31)
    assert _era_date("町別世帯数年齢１歳階級別人口統計（全市） 令和元年１２月３１日現在 ※1.") == date(2019, 12, 31)
    assert _era_date("令和8年11月30日現在") == date(2026, 11, 30)
    with pytest.raises(ValueError):
        _era_date("年齢階級別人口統計")


def test_age_group_reads_five_year_and_one_year_headings():
    assert _age_group("0～4歳") == ("0～4歳", 0, 4)
    assert _age_group("０～４歳") == ("0～4歳", 0, 4)
    assert _age_group("10〜14歳") == ("10～14歳", 10, 14)  # 波ダッシュも全角チルダにそろえる
    assert _age_group("80歳以上") == ("80歳以上", 80, None)
    assert _age_group("0歳") == ("0歳", 0, 0)
    assert _age_group("人口_99歳") == ("99歳", 99, 99)
    assert _age_group("100歳以上") == ("100歳以上", 100, None)
    # 再掲の列（65 歳以上の内数）は階級ではない
    assert _age_group("再_65歳以上") is None
    assert _age_group("再掲65歳～") is None
    assert _age_group("合計") is None


PAGE = """
<p>ここから本文です。</p>
<h2>2012年7月～</h2>
<h3>2026年</h3><ul><li><a href="/documents/11527/202611zensi.xlsx" class="icon_excel">11月</a></li>
<li><a href="/documents/11527/202610zensi.xlsx">10月</a></li></ul>
<h3>2025年</h3><ul><li><a href="/documents/11527/202512zensi.xlsx">12月</a></li>
<li><a href="/documents/11527/202501zensi.xlsx">1月</a></li></ul>
<h2><a id="x">2001～2008年</a></h2>
<ul><li><a href="/documents/11527/juuki2012_1.xls">2008年</a></li>
<li><a href="/documents/11527/juuki1312_1.xls">2001年</a></li></ul>
<h2>1994～2000年</h2>
<ul><li><a href="/documents/11527/juuki1212_1.pdf">2000年</a></li>
<li><a href="/documents/11527/juuki0701_1.pdf">1995年1月末</a></li></ul>
"""


def test_links_reads_months_under_year_headings_and_year_links():
    links = _links(PAGE)
    assert (2026, 11, "https://www.city.kobe.lg.jp/documents/11527/202611zensi.xlsx") in links
    assert (2025, 1, "https://www.city.kobe.lg.jp/documents/11527/202501zensi.xlsx") in links
    assert (2008, 12, "https://www.city.kobe.lg.jp/documents/11527/juuki2012_1.xls") in links
    assert (2000, 12, "https://www.city.kobe.lg.jp/documents/11527/juuki1212_1.pdf") in links
    # 「1995年1月末」は 12 月末の資料ではない
    assert all(not url.endswith("juuki0701_1.pdf") for _, _, url in links)


def test_select_takes_december_of_each_year_and_the_latest_month_of_the_last_year():
    links = [(y, 12, f"u{y}") for y in range(2001, 2026)] + [(2025, 1, "jan"), (2026, 10, "o"), (2026, 11, "n"), (2000, 12, "pdf")]
    selected = _select(links)
    assert selected[0] == (2001, 12, "u2001")  # 2000 年以前の PDF は取り込まない
    assert selected[-2:] == [(2025, 12, "u2025"), (2026, 11, "n")]
    assert len(selected) == 26
    # 最新の年に 12 月末があれば、その年は 12 月末
    assert _select(links + [(2026, 12, "d")])[-1] == (2026, 12, "d")


def test_select_stops_on_a_missing_december_or_two_links_for_a_month():
    with pytest.raises(ValueError):
        _select([(2001, 12, "a"), (2003, 12, "c")])
    with pytest.raises(ValueError):
        _select([(2001, 12, "a"), (2001, 12, "b")])
    with pytest.raises(RuntimeError):
        _select([(2000, 12, "a")])


# ---- 合成した Excel ----


def _title(sheet, text):
    sheet.append([text])


def _five_year_workbook(path, title="町別・男女別・世帯数・５歳階級人口統計（平成13年12月31日現在）", towns=None):
    """5 歳階級の年。区ごとのシートと、須磨区とは別のシートの北須磨。"""
    book = openpyxl.Workbook()
    book.remove(book.active)
    header = ["町コード", "町名", "世帯数", "男", "女", "合計", "0～4歳", "5～9歳", "80歳以上", "再掲65歳～"]
    for index, (name, label) in enumerate([*[(w, w) for w in WARDS], ("北須磨", "北須磨支所")]):
        sheet = book.create_sheet(f"{index:02d}{name}")
        _title(sheet, title)
        sheet.append([f"{label}（日本人＋外国人）"])
        sheet.append(header)
        rows = (towns or {}).get(name) or [[1001.0, "あ町１丁目    ", 10.0, 6.0, 5.0, 11.0, 4.0, 5.0, 2.0, 2.0]]
        for row in rows:
            sheet.append(row)
    book.save(path)


def test_five_year_workbook_has_town_rows_with_the_ward_of_each_sheet(tmp_path):
    path = tmp_path / "juuki.xlsx"
    _five_year_workbook(path, towns={"北須磨": [[14001.0, "神の谷１丁目", 3.0, 2.0, 2.0, 4.0, 1.0, 1.0, 2.0, 2.0]]})
    as_of, records = _parse_workbook(path, URL, (2001, 12))

    assert as_of == date(2001, 12, 31)
    assert [r["row_type"] for r in records] == [ROW_TOWN] * 10  # 区の合計の行は原典に無い
    assert [r["row_order"] for r in records] == list(range(1, 11))
    first = records[0]
    assert (first["city_code"], first["city_and_county"], first["street_address"]) == ("28101", "東灘区", "あ町1丁目")
    assert (first["household_total"], first["population_total"], first["population_male"], first["population_female"]) == (10, 11, 6, 5)
    assert first["source_url"] == URL
    # 年齢階級は 総数 + 3 階級（再掲の列は入らない）。男女別は町丁目の行に無い
    assert first["age_group"] == ["総数", "0～4歳", "5～9歳", "80歳以上"]
    assert first["age_from"] == [None, 0, 5, 80]
    assert first["age_to"] == [None, 4, 9, None]
    assert first["age_total"] == [11, 4, 5, 2]
    assert first["age_male"] == [None] * 4 and first["age_female"] == [None] * 4
    # 北須磨のシートの町は須磨区
    last = records[-1]
    assert (last["city_code"], last["city_and_county"], last["street_address"]) == ("28107", "須磨区", "神の谷1丁目")


def test_workbook_stops_when_the_month_differs_or_a_ward_is_missing(tmp_path):
    path = tmp_path / "juuki.xlsx"
    _five_year_workbook(path)
    with pytest.raises(ValueError, match="リンクの年月"):
        _parse_workbook(path, URL, (2002, 12))

    book = openpyxl.load_workbook(path)
    book.remove(book[next(n for n in book.sheetnames if n.endswith("北区"))])
    book.save(path)
    with pytest.raises(ValueError, match="9 区"):
        _parse_workbook(path, URL, (2001, 12))


def test_workbook_uses_the_most_common_date_of_the_sheets(tmp_path):
    path = tmp_path / "juuki.xlsx"
    _five_year_workbook(path)
    book = openpyxl.load_workbook(path)
    book["00東灘区"]["A1"] = "町別・男女別・世帯数・5歳階級人口統計（平成13年12月28日現在）"
    book.save(path)
    as_of, _ = _parse_workbook(path, URL, (2001, 12))
    assert as_of == date(2001, 12, 31)


def _one_year_workbook(path, hidden):
    """1 歳階級の年。行政区別のシート（神戸市）と区ごとのシート。北区は本区と北神出張所。"""
    book = openpyxl.Workbook()
    book.remove(book.active)
    overview = book.create_sheet("神戸市")
    overview.append(["町別世帯数年齢１歳階級別人口統計（全市）", "令和5年12月31日現在", "※1.世帯数・人口が小さい町は合算"])
    overview.append(["区CD", "行政区CD", "区名", "支所・出張所", "性別", "世帯数", "人口_総数", "人口_0歳", "人口_100歳以上", "再_65歳以上"])

    def units(code, ward, unit, household, total, male, female):
        for sex, values in (("＊合計＊", total), ("男", male), ("女", female)):
            overview.append([code, "00001", ward, unit, sex, household if sex == "＊合計＊" else 0, *values, 0])

    units("28100", "全市", "＊合計＊", 90, (19, 12, 7), (9, 6, 3), (10, 6, 4))
    for ward in WARDS:
        if ward == "北区":
            units("28109", ward, "＊合計＊", 20, (2, 1, 1), (1, 1, 0), (1, 0, 1))
            units("28109", ward, "本区", 12, (1, 1, 0), (1, 1, 0), (0, 0, 0))
            units("28109", ward, "北神出張所", 8, (1, 0, 1), (0, 0, 0), (1, 0, 1))
        else:
            units(WARD_CODES[ward], ward, "本区", 10, (2, 1, 1), (1, 1, 0), (1, 0, 1))

    for ward in WARDS:
        sheet = book.create_sheet(ward)
        sheet.append([None, f"町別世帯数年齢１歳階級別人口統計（{ward}）", None, "令和5年12月31日現在"])
        sheet.append(["区・支所", "区コード", "町コード", "町名", "世帯数", "男", "女", "合計", "0歳", "100歳以上", "再_65歳以上"])
        sheet.append([f"＊{ward}計＊", int(WARD_CODES[ward]), None, f"神戸市{ward}", 10, 1, 1, 2, 1, 1, 1])
        if ward == hidden:
            sheet.append([ward, int(WARD_CODES[ward]), 1001, "あ町", "↑", "↑", "↑", "↑", "↑", "↑", "↑"])
        else:
            sheet.append([ward, int(WARD_CODES[ward]), 1001, "あ町", 10, 1, 1, 2, 1, 1, 1])
    book.save(path)


def test_one_year_workbook_has_ward_unit_and_town_rows(tmp_path):
    path = tmp_path / "zensi.xlsx"
    _one_year_workbook(path, hidden="灘区")
    as_of, records = _parse_workbook(path, URL, (2023, 12))

    assert as_of == date(2023, 12, 31)
    kinds = [(r["row_type"], r["city_code"], r["street_address"]) for r in records if r["row_type"] != ROW_TOWN]
    assert kinds[0] == (ROW_CITY, CITY_CODE, None)
    assert records[0]["city_and_county"] == "神戸市"
    # 本区だけの区は区の合計。北区は、合計の行が区、本区の行が本区（町丁は「本区」）、出張所の行が支所・出張所（町丁は名前）
    assert [k for k in kinds if k[1] == "28101"] == [(ROW_WARD, "28101", None)]
    assert [k for k in kinds if k[1] == "28109"] == [
        (ROW_WARD, "28109", None),
        (ROW_MAIN, "28109", "本区"),
        (ROW_BRANCH, "28109", "北神出張所"),
    ]
    assert sum(r["row_type"] == ROW_WARD for r in records) == 9

    ward = next(r for r in records if r["row_type"] == ROW_WARD and r["city_code"] == "28109")
    assert (ward["household_total"], ward["population_total"], ward["population_male"], ward["population_female"]) == (20, 2, 1, 1)
    assert ward["age_group"] == ["総数", "0歳", "100歳以上"]
    assert ward["age_to"] == [None, 0, None]
    assert ward["age_total"] == [2, 1, 1] and ward["age_male"] == [1, 1, 0] and ward["age_female"] == [1, 0, 1]

    # 町丁目の行。合計の行（＊…計＊）は読まない。秘匿の町丁目の値はすべて None
    towns = [r for r in records if r["row_type"] == ROW_TOWN]
    assert len(towns) == 9
    hidden = next(r for r in towns if r["city_code"] == "28102")
    assert hidden["street_address"] == "あ町"
    assert hidden["household_total"] is None and hidden["population_total"] is None
    assert hidden["age_total"] == [None, None, None]
    shown = next(r for r in towns if r["city_code"] == "28101")
    assert (shown["population_total"], shown["population_male"], shown["population_female"]) == (2, 1, 1)
    assert shown["age_total"] == [2, 1, 1]


def test_five_year_overview_reads_the_ward_columns_and_the_branch_column(tmp_path):
    path = tmp_path / "matome.xlsx"
    _five_year_workbook(path, title="町別・男女別・世帯数・５歳階級人口統計（平成22年12月31日現在）")
    book = openpyxl.load_workbook(path)
    sheet = book.create_sheet("全市", 0)
    names = ["全　市", *[w.replace("区", "　区") if len(w) == 2 else w for w in WARDS]]
    sheet.append(["区別・男女別・５歳階級別人口統計（平成22年12月31日）"])
    sheet.append(["全市（日本人＋外国人）"])
    sheet.append([None, *names, "（再掲）"])
    sheet.append([None] * 11 + ["北須磨"])
    # 全市 + 9 区 + 再掲の 11 列
    sheet.append(["世帯数", *range(100, 110), 50])
    sheet.append(["人口総数", *range(200, 210), 90])
    sheet.append(["０～４歳", *range(10, 20), 4])
    sheet.append(["80歳以上", *range(20, 30), 5])
    sheet.append(["（再掲）"])
    sheet.append(["0～14歳", *range(1, 11), 1])
    sheet.append(["男", *range(300, 310), 40])
    sheet.append(["０～４歳", *range(30, 40), 3])
    sheet.append(["80歳以上", *range(40, 50), 4])
    sheet.append(["（再掲）"])
    sheet.append(["女", *range(400, 410), 50])
    sheet.append(["０～４歳", *range(50, 60), 2])
    sheet.append(["80歳以上", *range(60, 70), 3])
    book.save(path)
    # 11 列の見出しに合わせて、列の数が足りない行は None で埋まる

    _, records = _parse_workbook(path, URL, (2010, 12))

    overview = [r for r in records if r["row_type"] != ROW_TOWN]
    assert [(r["row_type"], r["city_code"], r["street_address"]) for r in overview][:3] == [
        (ROW_CITY, CITY_CODE, None),
        (ROW_WARD, "28101", None),
        (ROW_WARD, "28102", None),
    ]
    assert [r["row_type"] for r in overview].count(ROW_WARD) == 9
    branch = overview[-1]
    # （再掲）の北須磨は須磨区の内数で、本区の行は無い
    assert (branch["row_type"], branch["city_code"], branch["street_address"]) == (ROW_BRANCH, "28107", "北須磨支所")
    assert branch["household_total"] == 50 and branch["population_total"] == 90 and branch["population_male"] == 40
    assert branch["age_group"] == ["総数", "0～4歳", "80歳以上"]  # 再掲の 0～14歳 は階級に入らない
    assert branch["age_total"] == [90, 4, 5] and branch["age_male"] == [40, 3, 4] and branch["age_female"] == [50, 2, 3]
    city = overview[0]
    assert city["household_total"] == 100 and city["age_total"] == [200, 10, 20]
    assert city["city_and_county"] == "神戸市"


def test_download_writes_town_and_age_ndjson(tmp_path, monkeypatch):
    workbook = tmp_path / "juuki.xlsx"
    _five_year_workbook(workbook)
    url = "https://example.test/documents/11527/juuki1312_1.xlsx"
    monkeypatch.setattr("pipelines.town_population._select", lambda links: [(2001, 12, url)])
    monkeypatch.setattr(
        "pipelines.town_population._get",
        lambda target: PAGE.encode() if target.endswith(".html") else workbook.read_bytes(),
    )

    dest = tmp_path / "out"
    download_town_population(str(dest))

    towns = [json.loads(line) for line in (dest / "town_population.ndjson").read_text().splitlines()]
    ages = [json.loads(line) for line in (dest / "town_population_by_age.ndjson").read_text().splitlines()]
    assert len(towns) == len(ages) == 10
    assert towns[0]["as_of_date"] == "2001-12-31" and towns[0]["year"] == "2001"
    assert towns[0]["street_address"] == "あ町1丁目" and towns[0]["source_url"] == url
    assert ages[0]["age_group"] == ["総数", "0～4歳", "5～9歳", "80歳以上"]
    assert ages[0]["age_total"] == [11, 4, 5, 2]
    assert (dest / "source.ndjson").read_text().count("\n") == 1
