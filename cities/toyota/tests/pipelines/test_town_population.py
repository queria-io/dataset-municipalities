"""豊田市「町丁字別人口・世帯数」「町丁字別年齢別人口（各歳）」の取得処理のテスト。"""

import io
import json
from datetime import date

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    DISTRICTS,
    LICENSE_SENTENCE,
    LICENSE_URL,
    TERMS_PAGE,
    _check_page,
    _check_page_date,
    _int,
    _label_date,
    _page_files,
    _select_points,
    _town_name,
    parse_age,
    parse_population,
)

AS_OF = date(2024, 5, 1)
URL = "https://example.test/m355.xlsx"
LABEL = "令和６年５月１日現在"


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


def _values(total: int, male: int, households: int) -> tuple[int, int, int, int]:
    return (total, male, total - male, households)


def _new_sheet(
    towns: dict[str, list[tuple[str, tuple]]], label: str = LABEL
) -> list[list]:
    """最新版のシート。towns は地区 -> [(町字コード, 町丁字名, 値)] を、どの地区も 1 行以上。"""
    rows = [[label]]
    rows.append(
        ["町字コード", "地区名", "町名", "町・丁字名", "人口", None, None, "世帯数", None]
        + ["地区名", "人口", None, None, "世帯数"]
    )
    rows.append([None] * 4 + ["総数", "男", "女", None, None, None, "総数", "男", "女"])
    left, sums = [], {}
    for district, items in towns.items():
        for code, name, (total, male, female, households) in items:
            town = name.split("町")[0] + "町"
            left.append([code, district, town, name, total, male, female, households])
            acc = sums.setdefault(district, [0, 0, 0, 0])
            for k, v in enumerate((total, male, female, households)):
                acc[k] += v
    right = [["全市", *[sum(s[k] for s in sums.values()) for k in range(4)]]]
    right += [[district, *sums[district]] for district in towns]
    for k in range(max(len(left), len(right))):
        row = left[k] if k < len(left) else [None] * 8
        row = row + [None]
        row += right[k] if k < len(right) else [None] * 5
        rows.append(row)
    return rows


def _town(district: str) -> str:
    return district.removesuffix("地区") + "町"


def _districts(extra: dict | None = None) -> dict[str, list]:
    """どの地区も、丁目 1 行（1 つ目の地区は、町名だけの行と字の行も）。"""
    data = {}
    for k, district in enumerate(DISTRICTS, 1):
        code = f"{k:02d}"
        data[district] = [
            (f"{code}0001", f"{_town(district)}1丁目", _values(10, 4, 4)),
        ]
    data["挙母地区"] = [
        ("010000", "挙母町", _values(3, 1, 1)),
        ("010001", "挙母町1丁目", _values(10, 4, 4)),
        ("010002", "挙母町大字", _values(5, 2, 2)),
    ]
    data.update(extra or {})
    return data


def test_int_reads_numbers_and_treats_a_dash_as_zero():
    assert _int(12.0) == 12
    assert _int("1,866") == 1866
    assert _int("-") == 0
    assert _int(None) is None
    assert _int("") is None
    with pytest.raises(ValueError):
        _int("あ")
    with pytest.raises(ValueError):
        _int(1.5)
    with pytest.raises(TypeError):
        _int(True)


def test_town_name_removes_spaces_and_makes_digits_half_width_but_keeps_other_spellings():
    assert _town_name("逢妻町　１丁目") == "逢妻町1丁目"
    assert _town_name("三ツ久保町") == "三ツ久保町"
    assert _town_name("鴛鴨町ヶ崎") == "鴛鴨町ヶ崎"
    assert _town_name("折平町\ue6cd口") == "折平町柵口"
    assert _town_name("白川町東\ue6d5畝") == "白川町東畈畝"
    with pytest.raises(ValueError):
        _town_name("折平町\ue000口")
    with pytest.raises(ValueError):
        _town_name("a\x00b")


def test_label_date_reads_the_japanese_era_date():
    assert _label_date("令和８年１２月１日現在", "x") == date(2026, 12, 1)
    assert _label_date("令和元年5月1日現在", "x") == date(2019, 5, 1)
    with pytest.raises(ValueError):
        _label_date("12月1日現在", "x")


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    points = [
        date(2013, 6, 1),
        date(2013, 12, 1),
        date(2014, 1, 1),
        date(2014, 2, 1),
        date(2026, 11, 1),
        date(2026, 12, 1),
    ]
    assert _select_points(points) == [
        date(2013, 6, 1),
        date(2014, 1, 1),
        date(2026, 12, 1),
    ]


def test_select_points_prefers_the_earlier_point_when_two_are_equally_near():
    even = [date(2013, 12, 17), date(2014, 1, 16), date(2014, 8, 1)]
    assert _select_points(even) == [date(2013, 12, 17), date(2014, 8, 1)]


def test_select_points_drops_a_year_whose_nearest_point_is_over_183_days_away():
    points = [date(2013, 6, 1), date(2014, 1, 1), date(2015, 9, 1), date(2016, 1, 1)]
    assert _select_points(points) == [
        date(2013, 6, 1),
        date(2014, 1, 1),
        date(2016, 1, 1),
    ]


def test_parse_population_reads_city_districts_towns_and_leaves_in_order():
    rows = parse_population(AS_OF, URL, _book({"s": _new_sheet(_districts())}))
    types = [r["row_type"] for r in rows]
    assert types[:8] == ["市", "地区", "町", "町名のみ", "丁目", "字", "地区", "町"]
    assert rows[0]["street_address"] == ""
    assert rows[1]["street_address"] == "挙母地区"
    assert rows[2]["street_address"] == "挙母町"
    assert rows[3]["street_address"] == "挙母町(町名のみ)"
    assert rows[5]["street_address"] == "挙母町大字"
    # 町の合計は町名のみの行と丁目・字の行の和
    assert [rows[2][k] for k in ("population_total", "household_total")] == ["18", "7"]
    assert [r["row_order"] for r in rows] == list(range(1, len(rows) + 1))
    assert {r["city_code"] for r in rows} == {"23211"}
    assert rows[0]["population_total"] == str(
        sum(int(r["population_total"]) for r in rows if r["row_type"] == "地区")
    )


def test_parse_population_makes_one_town_row_when_the_town_has_only_a_town_name_row():
    data = _districts({"旭地区": [("110000", "旭町", _values(10, 4, 4))]})
    rows = parse_population(AS_OF, URL, _book({"s": _new_sheet(data)}))
    assert [r["row_type"] for r in rows if r["street_address"].startswith("旭町")] == ["町"]


def test_parse_population_stops_when_the_sheet_date_differs():
    with pytest.raises(ValueError, match="日付"):
        parse_population(
            AS_OF, URL, _book({"s": _new_sheet(_districts(), "令和６年１月１日現在")})
        )


def test_parse_population_stops_when_a_district_is_missing():
    data = _districts()
    del data["稲武地区"]
    with pytest.raises(ValueError, match="全市・地区"):
        parse_population(AS_OF, URL, _book({"s": _new_sheet(data)}))


def test_parse_population_stops_when_the_district_total_differs_from_the_towns():
    sheet = _new_sheet(_districts())
    for row in sheet[3:]:
        if row[9] == "挙母地区":
            row[10] += 1
    with pytest.raises(ValueError, match="合計"):
        parse_population(AS_OF, URL, _book({"s": sheet}))


def test_parse_population_stops_on_a_blank_value_a_bad_code_and_a_foreign_name():
    sheet = _new_sheet(_districts())
    sheet[4][5] = None
    with pytest.raises(ValueError, match="空欄"):
        parse_population(AS_OF, URL, _book({"s": sheet}))
    sheet = _new_sheet(_districts())
    sheet[4][0] = "1"
    with pytest.raises(ValueError, match="6 桁"):
        parse_population(AS_OF, URL, _book({"s": sheet}))
    sheet = _new_sheet(_districts())
    sheet[6][3] = "別町1丁目"
    with pytest.raises(ValueError, match="始まりません"):
        parse_population(AS_OF, URL, _book({"s": sheet}))


def test_parse_population_reads_a_dash_as_zero():
    data = _districts({"稲武地区": [("120001", "稲武町1丁目", (10, 0, 10, 4))]})
    sheet = _new_sheet(data)
    for row in sheet[3:]:
        if row[0] == "120001":
            assert row[5] == 0
            row[5] = "-"
    rows = parse_population(AS_OF, URL, _book({"s": sheet}))
    assert rows[-1]["population_male"] == "0"


def _old_blocks() -> tuple[list[tuple], list[tuple]]:
    """旧版の左の段・右の段の行（名前・人口・男・女・世帯数）。どの地区も町 1 つ。
    挙母地区の町は、町名だけの行と丁目の行を持つ。稲武地区の町は、町の合計と同じ名前の行 1 行だけ。"""
    blank = (None,) * 5
    blocks = []
    for k, district in enumerate(DISTRICTS):
        town = _town(district)
        if k == 0:
            rows = [
                (district, 20, 10, 10, 10),
                (town, 20, 10, 10, 10),
                (town, 8, 4, 4, 4),
                (f"{town}1丁目", 12, 6, 6, 6),
            ]
        elif district == "稲武地区":
            rows = [(district, 10, 4, 6, 4), (town, 10, 4, 6, 4), (town, 10, 4, 6, 4)]
        else:
            rows = [
                (district, 10, 4, 6, 4),
                (town, 10, 4, 6, 4),
                (f"{town}1丁目", 10, 4, 6, 4),
            ]
        blocks.append(rows + [blank])
    left = [("全市", 130, 54, 76, 54)] + [r for b in blocks[:6] for r in b]
    right = [r for b in blocks[6:] for r in b]
    return left, right


def _old_sheet(left: list[tuple], right: list[tuple]) -> list[list]:
    """旧版の xlsx のシート。見出し 2 行、70 行のページ 1 つ。"""
    sheet = [
        ["町・丁字名", "人口", None, None, "世帯数"] * 2,
        [None, "総数", "男", "女", None] * 2,
    ]
    for k in range(70):
        row = list(left[k]) if k < len(left) else [None] * 5
        row += list(right[k]) if k < len(right) else [None] * 5
        sheet.append(row)
    return sheet


def test_parse_population_reads_the_old_layout_with_a_town_name_only_row_and_a_merged_town():
    left, right = _old_blocks()
    rows = parse_population(
        date(2019, 1, 1), URL, _book({"s": _old_sheet(left, right)})
    )
    types = {r["street_address"]: r["row_type"] for r in rows}
    assert types["挙母町(町名のみ)"] == "町名のみ"
    assert types["挙母町1丁目"] == "丁目"
    assert types["稲武町"] == "町"
    assert [r["row_type"] for r in rows if "稲武" in r["street_address"]] == ["地区", "町"]
    assert [r["row_type"] for r in rows if r["street_address"].startswith("挙母")] == [
        "地区", "町", "町名のみ", "丁目",
    ]
    assert rows[0]["population_total"] == "130"


def test_parse_population_stops_in_the_old_layout_when_the_town_total_differs_from_its_rows():
    left, right = _old_blocks()
    left[3] = ("挙母町", 9, 4, 5, 4)
    with pytest.raises(ValueError, match="合計"):
        parse_population(date(2019, 1, 1), URL, _book({"s": _old_sheet(left, right)}))


def test_parse_population_stops_in_the_old_layout_when_a_row_follows_without_a_blank_row():
    left, right = _old_blocks()
    left.insert(5, ("別の町", 0, 0, 0, 0))  # 丁目の行の次に、空の行なしで別の町
    with pytest.raises(ValueError):
        parse_population(date(2019, 1, 1), URL, _book({"s": _old_sheet(left, right)}))


def _page(sentence: str = LICENSE_SENTENCE, links: str = "", date_text: str = "") -> str:
    return (
        f'<html><body><div id="CONT"><p>{date_text}</p><p>{sentence}</p></div>'
        f'<a href="{LICENSE_URL}deed.ja">cc</a><a href="{TERMS_PAGE}">terms</a>{links}</body></html>'
    )


def test_check_page_requires_the_license_sentence_and_both_links():
    _check_page("https://example.test/p.html", _page())
    with pytest.raises(RuntimeError, match="ありません"):
        _check_page("https://example.test/p.html", _page(sentence="豊田市のデータです。"))
    with pytest.raises(RuntimeError, match="リンク"):
        _check_page(
            "https://example.test/p.html",
            _page().replace(TERMS_PAGE, "https://example.test/other"),
        )


def test_check_page_date_requires_the_listed_date_in_the_body():
    html = _page(date_text="豊田市の人口　2024年5月1日現在人口　詳細データ")
    _check_page_date("https://example.test/p.html", html, AS_OF)
    with pytest.raises(RuntimeError):
        _check_page_date("https://example.test/p.html", html, date(2024, 4, 1))


def test_page_files_finds_the_population_file_and_either_age_layout():
    base = "https://example.test/dir/p.html"
    population = '<a href="/_res/x/m355.xlsx">m</a>'
    district = "".join(
        f'<a href="/_res/x/s105_{key}.xlsx">a</a>' for key in tp.AGE_FILE_KEYS
    )
    url, ages = _page_files(base, population + district)
    assert url == "https://example.test/_res/x/m355.xlsx"
    assert [a.rsplit("/", 1)[-1] for a in ages] == [
        f"s105_{key}.xlsx" for key in tp.AGE_FILE_KEYS
    ]
    _, ages = _page_files(base, population + '<a href="/_res/x/s105.xlsx">a</a>')
    assert ages == ["https://example.test/_res/x/s105.xlsx"]
    with pytest.raises(RuntimeError):
        _page_files(base, district)
    with pytest.raises(RuntimeError):
        _page_files(base, population + district.replace("s105_koromo", "s105_x"))


def _age_file(district: str, entities: list[tuple[str, str, int]]) -> bytes:
    """地区ごとの年齢別人口のファイル。entities は (コード, 名前, 30 歳の人数)。男女は半分ずつ（人数は偶数）。"""
    header = ["町名・コード", "区分", "総数", *tp._AGE_COLUMNS, "65歳以上", "平均年齢"]
    rows = [header]
    for code, name, count in entities:
        for label, rowname, number in (
            ("男", code, count // 2),
            ("女", name, count // 2),
            ("計", None, count),
        ):
            ages = [0] * 121
            ages[30] = number
            rows.append([rowname, label, number, *ages, 0, 0])
        rows.append([None] * len(header))
    return _book({"s": rows})


def _population_records(counts: dict[str, int]) -> list[dict]:
    """12 地区、どの地区も町 1 つに丁目 1 行。counts は地区 -> 丁目の人口。"""
    data = {
        d: [(f"{k:02d}0001", f"{_town(d)}1丁目", _values(counts[d], counts[d] // 2, 1))]
        for k, d in enumerate(DISTRICTS, 1)
    }
    return parse_population(AS_OF, URL, _book({"s": _new_sheet(data)}))


def _age_files(counts: dict[str, int], skip: str | None = None) -> list[tuple[str, bytes]]:
    files = []
    for k, d in enumerate(DISTRICTS, 1):
        total = counts[d]
        entities = [
            ("00", "全市", 100),
            (f"{k:02d}", d, total),
            (f"{k:02d}0", _town(d), total),
            (f"{k:02d}0001", f"{_town(d)}1丁目", total),
        ]
        if d != skip:
            files.append((f"https://example.test/s105_{k}.xlsx", _age_file(d, entities)))
    return files


COUNTS = {d: 10 + 2 * k for k, d in enumerate(DISTRICTS)}


def test_parse_age_reads_total_and_single_years_in_the_order_of_the_population_table():
    population = _population_records(COUNTS)
    rows = parse_age(AS_OF, _age_files(COUNTS), population)
    assert len(rows) == 12 * 102
    first = rows[:102]
    assert [r["age_group"] for r in first][:3] == ["総数", "0歳", "1歳"]
    assert first[-1]["age_group"] == "100歳以上"
    assert (first[-1]["age_from"], first[-1]["age_to"]) == ("100", "")
    assert (first[0]["age_from"], first[0]["age_to"]) == ("", "")
    assert first[31]["age_group"] == "30歳"
    assert first[31]["population_total"] == str(COUNTS["挙母地区"])
    assert first[31]["population_male"] == str(COUNTS["挙母地区"] // 2)
    assert {r["row_type"] for r in rows} == {"丁目"}
    assert [r["row_order"] for r in rows[::102]] == list(range(1, 13))


def test_parse_age_stops_when_a_town_is_missing_or_not_in_the_population_table():
    population = _population_records(COUNTS)
    with pytest.raises(ValueError, match="町丁字が違います"):
        parse_age(AS_OF, _age_files(COUNTS, skip="稲武地区"), population)
    files = _age_files(COUNTS)
    other = dict(COUNTS)
    other["稲武地区"] = 4
    bad = _age_files(other)
    files[-1] = bad[-1]
    with pytest.raises(ValueError, match="値が人口の表と一致しません"):
        parse_age(AS_OF, files, population)


def test_parse_age_stops_when_the_age_sum_differs_from_the_total():
    population = _population_records(COUNTS)
    files = _age_files(COUNTS)
    url, data = files[0]
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb.active
    ws["C2"] = 99
    out = io.BytesIO()
    wb.save(out)
    files[0] = (url, out.getvalue())
    with pytest.raises(ValueError, match="年齢の和"):
        parse_age(AS_OF, files, population)


def test_parse_age_reads_only_the_first_block_of_a_listed_duplicated_district(
    monkeypatch,
):
    population = _population_records(COUNTS)
    files = _age_files(COUNTS)
    d = "挙母地区"
    entities = [
        ("00", "全市", 100),
        ("01", d, COUNTS[d]),
        ("010", _town(d), COUNTS[d]),
        ("010001", f"{_town(d)}1丁目", COUNTS[d]),
        ("01", d, 2),
        ("010", "別町", 2),
        ("010009", "別町1丁目", 2),
    ]
    files[0] = (files[0][0], _age_file(d, entities))
    with pytest.raises(ValueError, match="重複"):
        parse_age(AS_OF, files, population)
    monkeypatch.setitem(tp.AGE_DUPLICATE_BLOCKS, AS_OF, {d})
    assert len(parse_age(AS_OF, files, population)) == 12 * 102
    # 重複が無いのに表にあるときは止まる
    with pytest.raises(ValueError, match="対応表"):
        parse_age(AS_OF, _age_files(COUNTS), population)


def test_parse_age_corrects_the_listed_name_only_in_the_listed_direction(monkeypatch):
    population = _population_records(COUNTS)
    files = _age_files(COUNTS)
    d = "挙母地区"
    entities = [
        ("00", "全市", 100),
        ("01", d, COUNTS[d]),
        ("010", "挙町", COUNTS[d]),
        ("010001", "挙町1丁目", COUNTS[d]),
    ]
    files[0] = (files[0][0], _age_file(d, entities))
    with pytest.raises(ValueError, match="町丁字が違います"):
        parse_age(AS_OF, files, population)
    monkeypatch.setitem(
        tp.AGE_NAME_CORRECTIONS, (d, "挙町1丁目"), "挙母町1丁目"
    )
    assert len(parse_age(AS_OF, files, population)) == 12 * 102
    # 原典が直っていれば何もしない
    assert len(parse_age(AS_OF, _age_files(COUNTS), population)) == 12 * 102


PAIR = ("挙母町1丁目", "挙母町2丁目")


def _pair_point(population: list[tuple], ages: list[int]) -> tuple[list[dict], list]:
    """挙母地区に 2 つの丁目がある時点。population は丁目ごとの (人口, 男, 女, 世帯数)、ages は丁目ごとの年齢別の人口。"""
    towns = {
        d: [(f"{k:02d}0001", f"{_town(d)}1丁目", _values(10, 5, 4))]
        for k, d in enumerate(DISTRICTS, 1)
    }
    towns["挙母地区"] = [
        (f"01000{k}", name, values)
        for k, (name, values) in enumerate(zip(PAIR, population), 1)
    ]
    records = parse_population(AS_OF, URL, _book({"s": _new_sheet(towns)}))
    files = []
    for k, d in enumerate(DISTRICTS, 1):
        leaves = (
            list(zip(PAIR, ages)) if d == "挙母地区" else [(f"{_town(d)}1丁目", 10)]
        )
        total = sum(n for _, n in leaves)
        entities = [("00", "全市", 100), (f"{k:02d}", d, total), (f"{k:02d}0", _town(d), total)]
        entities += [(f"{k:02d}000{i}", name, n) for i, (name, n) in enumerate(leaves, 1)]
        files.append((f"https://example.test/s105_{k}.xlsx", _age_file(d, entities)))
    return records, files


def test_parse_age_swaps_the_listed_pair_only_when_the_values_are_crossed(monkeypatch):
    monkeypatch.setattr(tp, "POPULATION_VALUE_SWAPS", [("挙母地区", *PAIR)])
    values = [(10, 5, 5, 4), (6, 3, 3, 2)]
    for ages, expected in (([10, 6], ["10", "6"]), ([6, 10], ["6", "10"])):
        population, files = _pair_point(values, ages)
        parse_age(AS_OF, files, population)
        rows = [r for r in population if r["street_address"] in PAIR]
        assert [r["population_total"] for r in rows] == expected
        assert [r["household_total"] for r in rows] == (["4", "2"] if ages == [10, 6] else ["2", "4"])
    population, files = _pair_point(values, [8, 8])
    with pytest.raises(tp.NoFallbackError, match="一致しません"):
        parse_age(AS_OF, files, population)


def test_fetcher_retries_a_truncated_download(tmp_path, monkeypatch):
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
    monkeypatch.setattr(tp, "_check_file", lambda path, url: None)
    fetcher = tp._Fetcher(tmp_path, 2000)
    path, status = fetcher.get(
        (date(2026, 12, 1), "https://example.test/_res/a/001/m355.xlsx")
    )
    assert (status, len(calls)) == ("downloaded", 3)
    assert path.read_bytes() == good


def _run_download(
    tmp_path, monkeypatch, broken: set[date], error=ValueError, stage="population"
) -> list[dict]:
    """3 時点の一覧で、broken の時点の読み取りが失敗するときの source.ndjson。"""
    points = [date(2024, 1, 1), date(2024, 4, 1), date(2024, 5, 1)]
    monkeypatch.setattr(tp, "month_pages", lambda: {p: f"page-{p}" for p in points})
    monkeypatch.setattr(tp, "_text", lambda url: "")
    monkeypatch.setattr(tp, "_check_page", lambda url, html: None)
    monkeypatch.setattr(tp, "_check_page_date", lambda url, html, as_of: None)
    monkeypatch.setattr(tp, "_page_files", lambda url, html: (f"{url}/m", [f"{url}/a"]))
    (tmp_path / "x").write_bytes(b"")
    monkeypatch.setattr(tp._Fetcher, "get", lambda self, item: (tmp_path / "x", "cached"))

    def fail(at, as_of):
        if at == stage and as_of in broken:
            raise error("broken")

    def parse(as_of, url, data):
        fail("population", as_of)
        return [{"as_of_date": as_of.isoformat()}]

    def parse_ages(as_of, files, population):
        fail("age", as_of)
        return []

    monkeypatch.setattr(tp, "parse_population", parse)
    monkeypatch.setattr(tp, "parse_age", parse_ages)
    tp.download_town_population(str(tmp_path))
    return [json.loads(line) for line in (tmp_path / "source.ndjson").read_text().splitlines()]


def test_download_uses_the_previous_point_when_the_latest_has_a_source_error(
    tmp_path, monkeypatch
):
    entries = _run_download(tmp_path, monkeypatch, {date(2024, 5, 1)})
    used = [e["as_of_date"] for e in entries if e["kind"] == "population" and e["status"] != "skipped"]
    assert used == ["2024-01-01", "2024-04-01"]
    assert {(e["as_of_date"], e["reason"]) for e in entries if e["status"] == "skipped"} == {
        ("2024-05-01", "broken")
    }


def test_download_stops_when_two_points_in_a_row_or_an_older_point_have_errors(
    tmp_path, monkeypatch
):
    with pytest.raises(RuntimeError, match="ひとつ前"):
        _run_download(tmp_path, monkeypatch, {date(2024, 4, 1), date(2024, 5, 1)})
    with pytest.raises(ValueError, match="broken"):
        _run_download(tmp_path, monkeypatch, {date(2024, 1, 1)})


# 表に無い外字は人口の表の読み取りで、値の入れ替わりがどちらの向きでも合わない誤りは年齢別人口の読み取りで分かる
@pytest.mark.parametrize("stage", ["population", "age"])
def test_download_does_not_fall_back_on_a_no_fallback_error(tmp_path, monkeypatch, stage):
    with pytest.raises(tp.NoFallbackError, match="broken"):
        _run_download(
            tmp_path, monkeypatch, {date(2024, 5, 1)}, tp.NoFallbackError, stage
        )
