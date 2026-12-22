"""富山市「町丁別人口・世帯集計表」「町丁別・年齢別人口」の取得処理のテスト。"""

from datetime import date
from pathlib import Path

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    _check_terms,
    _label_date,
    _number,
    _one,
    _select_points,
    cross_check,
    listing,
    parse_age,
    parse_population,
)

URL = "https://example.test/dataset/x/resource/y/download/shukei2412.xlsx"
AS_OF = date(2024, 12, 31)


def _book(rows: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    import io

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _population_rows(
    label: str = "令和6年12月末",
    towns: tuple = (("桜町一丁目", 10, 20, 30), ("安住町", 1, 2, 3)),
    district_total: tuple | None = None,
    area_total: tuple | None = None,
    city_total: tuple | None = None,
    extra: list[list] = (),
) -> list[list]:
    """題名・日付・見出しの後に、町丁 2 行、地区の合計、地域の合計、総合計の行がある 1 シート。
    町丁は (名前, 世帯数, 男, 女)。合計は (世帯数, 男, 女, 計) で、省くと子の和。"""

    def total(items):
        return tuple(sum(t[i] for t in items) for i in (1, 2, 3))

    household, male, female = total(towns)
    district = district_total or (household, male, female, male + female)
    area = area_total or district
    city = city_total or area
    rows = [
        ["町丁別人口・世帯集計表", None, None, None, None, None, None],
        [None, None, None, None, label, None, None],
        ["地区名", None, "通称町名", "世帯数", "男", "女", "計"],
    ]
    for i, (name, *values) in enumerate(towns):
        rows.append([1 if i == 0 else "", "総曲輪" if i == 0 else "", name, values[0], values[1], values[2], values[1] + values[2]])
    rows.append(["", "", "＊総曲輪計＊", *district])
    rows.append([100, "富山地域計", "富山地域計", *area])
    rows.append([9999, "総合計", "＊総合計＊", *city])
    return rows + list(extra)


def test_parse_population_rows_and_order():
    rows = parse_population(AS_OF, URL, _book(_population_rows()))
    assert [(r["row_type"], r["street_address"]) for r in rows] == [
        ("市", ""),
        ("地域", "富山地域"),
        ("地区", "総曲輪"),
        ("町丁", "桜町一丁目"),
        ("町丁", "安住町"),
    ]
    assert [r["row_order"] for r in rows] == [1, 2, 3, 4, 5]
    assert rows[0] == {
        "year": "2024",
        "as_of_date": "2024-12-31",
        "row_order": 1,
        "city_code": "16201",
        "city_and_county": "富山市",
        "row_type": "市",
        "street_address": "",
        "household_total": "11",
        "population_male": "22",
        "population_female": "33",
        "population_total": "55",
        "source_url": URL,
    }
    assert rows[3]["household_total"] == "10"
    assert rows[3]["population_total"] == "50"


def test_population_sum_mismatch_stops():
    with pytest.raises(ValueError, match="子の和"):
        parse_population(AS_OF, URL, _book(_population_rows(district_total=(11, 22, 33, 56))))
    with pytest.raises(ValueError, match="子の和"):
        parse_population(AS_OF, URL, _book(_population_rows(city_total=(11, 22, 33, 54))))


def test_population_sheet_date_must_match():
    with pytest.raises(ValueError, match="シートの日付"):
        parse_population(AS_OF, URL, _book(_population_rows(label="令和6年11月末")))


def test_population_head_must_match():
    rows = _population_rows()
    rows[2][4] = "女"
    with pytest.raises(ValueError, match="見出し"):
        parse_population(AS_OF, URL, _book(rows))


def test_population_rows_after_city_total_stop():
    rows = _population_rows(extra=[["", "", "桜町二丁目", 1, 1, 1, 2]])
    with pytest.raises(ValueError, match="総合計の行の後"):
        parse_population(AS_OF, URL, _book(rows))


def test_population_cell_not_a_number_stops():
    rows = _population_rows()
    rows[3][3] = "x"
    with pytest.raises(ValueError, match="数値"):
        parse_population(AS_OF, URL, _book(rows))


def test_population_town_name_with_private_use_character_stops():
    rows = _population_rows(towns=(("桜町\ue000", 10, 20, 30), ("安住町", 1, 2, 3)))
    with pytest.raises(ValueError, match="読めない文字"):
        parse_population(AS_OF, URL, _book(rows))


def test_population_town_names_are_normalized():
    rows = _population_rows(towns=(("桜町　１丁目", 10, 20, 30), ("安住町", 1, 2, 3)))
    result = parse_population(AS_OF, URL, _book(rows))
    assert result[3]["street_address"] == "桜町1丁目"


def test_population_without_city_total_has_no_city_row():
    rows = _population_rows()[:-1]
    result = parse_population(AS_OF, URL, _book(rows))
    assert [r["row_type"] for r in result] == ["地域", "地区", "町丁", "町丁"]


def test_population_skip_rows_stop_when_the_row_is_gone(monkeypatch):
    monkeypatch.setattr(tp, "POPULATION_SKIP_ROWS", {AS_OF: [("", "", "町名", "世帯数(日+外)", "男(日+外)", "女(日+外)", "計(日+外)")]})
    with pytest.raises(ValueError, match="POPULATION_SKIP_ROWS"):
        parse_population(AS_OF, URL, _book(_population_rows()))
    rows = _population_rows()
    rows.insert(3, ["", "", "町名", "世帯数\n（日＋外）", "男\n（日＋外）", "女\n（日＋外）", "計\n（日＋外）"])
    assert len(parse_population(AS_OF, URL, _book(rows))) == 5


AGE_DATE = date(2024, 3, 31)
AGE_URL = "https://example.test/dataset/x/resource/y/download/tyotyonenrei2403-1.xlsx"


def _age_values(male: list[int], female: list[int]) -> list[list]:
    """0〜100 歳・101 歳以上・【合計】の 103 行分の (男, 女, 計)。"""
    lines = [[m, f, m + f] for m, f in zip(male, female)]
    lines.append([sum(male), sum(female), sum(male) + sum(female)])
    return lines


def _block(code, area: str, name: str, male: list[int] | None = None, female: list[int] | None = None, hidden: bool = False, total=None) -> list[list]:
    male = male or [1] + [0] * 101
    female = female or [0, 1] + [0] * 100
    lines = _age_values(male, female)
    if hidden:
        lines = [["×", "×", "×"] for _ in range(102)] + [list(total or lines[-1])]
    elif total is not None:
        lines[-1] = list(total)
    labels = [*range(101), "101～", "【合計】"]
    rows = []
    for k, (label, values) in enumerate(zip(labels, lines)):
        head = [code, area, name] if k == 0 else [None, "", ""]
        rows.append([*head, label, *values])
    return rows


def _age_sheet(blocks: list[list[list]], label: str = "令和6年3月末") -> list[list]:
    rows = [
        ["町丁別・年齢別人口", None, None, None, None, None, None],
        [None, None, None, None, None, label, None],
        ["地区名", None, "通称町名", "年齢", "男", "女", "計"],
    ]
    for block in blocks:
        rows += block
    return rows


def _age_blocks(hidden: bool = False) -> list[list[list]]:
    """町丁 2 つ、地区、地域、市のブロック（原典と同じく、町丁が先、合計が後）。hidden のときは、安住町の年齢が秘匿（男 0・女 2 の総数だけ）で、
    親の合計の行には、秘匿された人も 1 歳ごとの値に入っている。"""
    town_a = _block(1, "総曲輪", "桜町一丁目")
    if hidden:
        town_b = _block(1, "総曲輪", "安住町", hidden=True, total=(0, 2, 2))
        male, female = [1] + [0] * 101, [0, 3] + [0] * 100
    else:
        town_b = _block(1, "総曲輪", "安住町")
        male, female = [2] + [0] * 101, [0, 2] + [0] * 100
    return [
        town_a,
        town_b,
        _block("", "", "＊総曲輪計＊", male, female),
        _block(100, "富山地域計", "富山地域計", male, female),
        _block(9999, "総合計", "＊総合計＊", male, female),
    ]


def test_parse_age_rows():
    rows = parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(_age_blocks())))])
    blocks = [r for r in rows if r["age_group"] == "総数"]
    assert [(r["row_type"], r["street_address"]) for r in blocks] == [
        ("市", ""),
        ("地域", "富山地域"),
        ("地区", "総曲輪"),
        ("町丁", "桜町一丁目"),
        ("町丁", "安住町"),
    ]
    # どの行も、総数 + 0〜100 歳 + 101 歳以上の 103 行
    assert len(rows) == 103 * 5
    first = [r for r in rows if r["row_order"] == 1]
    assert [r["age_group"] for r in first][:3] == ["総数", "0歳", "1歳"]
    assert first[-1] | {"source_url": ""} == {
        "year": "2024",
        "as_of_date": "2024-03-31",
        "row_order": 1,
        "city_code": "16201",
        "city_and_county": "富山市",
        "row_type": "市",
        "street_address": "",
        "age_group": "101歳以上",
        "age_from": "101",
        "age_to": "",
        "population_total": "0",
        "population_male": "0",
        "population_female": "0",
        "source_url": "",
    }
    total = first[0]
    assert (total["age_from"], total["age_to"]) == ("", "")
    assert (total["population_male"], total["population_female"], total["population_total"]) == ("2", "2", "4")
    one_year = first[2]
    assert (one_year["age_group"], one_year["age_from"], one_year["age_to"]) == ("1歳", "1", "1")
    assert one_year["population_female"] == "2"


def test_parse_age_suppressed_town_keeps_only_total():
    rows = parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(_age_blocks(hidden=True))))])
    town = [r for r in rows if r["street_address"] == "安住町"]
    assert len(town) == 103
    assert town[0]["age_group"] == "総数"
    assert (town[0]["population_male"], town[0]["population_female"], town[0]["population_total"]) == ("0", "2", "2")
    assert all(r["population_total"] == "" and r["population_male"] == "" for r in town[1:])


def test_age_town_with_suppressed_total_is_allowed_only_when_listed(monkeypatch):
    blocks = _age_blocks(hidden=True)
    blocks[1] = _block(1, "総曲輪", "安住町", hidden=True, total=("×", "×", "×"))
    with pytest.raises(ValueError, match="AGE_TOTAL_SUPPRESSED"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])
    monkeypatch.setattr(tp, "AGE_TOTAL_SUPPRESSED", {AGE_DATE: {"安住町"}})
    town = [r for r in parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))]) if r["street_address"] == "安住町"]
    assert town[0]["population_total"] == ""
    # 表の町丁の総数が公表されたら（原典が直ったら）止まる
    with pytest.raises(ValueError, match="対応表"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(_age_blocks(hidden=True))))])


def test_age_partially_suppressed_block_stops():
    blocks = _age_blocks()
    blocks[0][5][4:7] = ["×", "×", "×"]
    with pytest.raises(ValueError, match="一部だけが秘匿"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])


def test_age_sum_differs_from_total_stops():
    blocks = _age_blocks()
    blocks[0][5][4] = 5
    blocks[0][5][6] = 5
    with pytest.raises(ValueError, match="年齢の和"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])


def test_age_sum_difference_table_is_followed_and_stops_when_gone(monkeypatch):
    blocks = _age_blocks()
    # 桜町一丁目の 1 歳ごとの和が、合計の行より男・計で 1 大きい
    blocks[0][1][4] = 1
    blocks[0][1][6] = 2
    with pytest.raises(ValueError, match="年齢の和"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])
    monkeypatch.setattr(tp, "AGE_SUM_DIFFERENCES", {AGE_DATE: {("町丁", "桜町一丁目"): (1, 0, 1)}})
    assert len(parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])) == 103 * 5
    # 差が表と違えば止まる
    monkeypatch.setattr(tp, "AGE_SUM_DIFFERENCES", {AGE_DATE: {("町丁", "桜町一丁目"): (2, 0, 2)}})
    with pytest.raises(ValueError, match="年齢の和"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])
    # 表の行が原典に無ければ止まる
    monkeypatch.setattr(tp, "AGE_SUM_DIFFERENCES", {AGE_DATE: {("町丁", "存在しない町"): (1, 0, 1)}})
    with pytest.raises(ValueError, match="年齢の和|対応表"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])


def test_age_label_must_be_a_103_row_block():
    blocks = _age_blocks()
    blocks[0][3][3] = 5
    with pytest.raises(ValueError, match="年齢が"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])


def test_age_sheet_date_must_match():
    with pytest.raises(ValueError, match="シートの日付"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(_age_blocks(), label="令和5年3月末")))])


def test_age_duplicate_town_in_a_district_stops_unless_listed(monkeypatch):
    blocks = _age_blocks()
    blocks[1][0][2] = "桜町一丁目"
    with pytest.raises(ValueError, match="同じ町丁"):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])


def test_age_district_sum_mismatch_stops():
    blocks = _age_blocks()
    blocks[2][-1][4:7] = [3, 2, 5]
    blocks[2][1][4:7] = [3, 2, 5]
    with pytest.raises(ValueError):
        parse_age(AGE_DATE, [(AGE_URL, _book(_age_sheet(blocks)))])


def _population_records(total: tuple) -> list[dict]:
    return [
        {"row_type": "市", "street_address": "", "population_total": str(total[2]), "population_male": str(total[0]), "population_female": str(total[1])},
        {"row_type": "町丁", "street_address": "安住町", "population_total": str(total[2]), "population_male": str(total[0]), "population_female": str(total[1])},
    ]


def _age_records(total: tuple) -> list[dict]:
    return [
        {"row_type": "市", "street_address": "", "age_group": "総数", "population_total": str(total[2]), "population_male": str(total[0]), "population_female": str(total[1])},
        {"row_type": "市", "street_address": "", "age_group": "0歳", "population_total": "1", "population_male": "1", "population_female": "0"},
        {"row_type": "町丁", "street_address": "安住町", "age_group": "総数", "population_total": str(total[2]), "population_male": str(total[0]), "population_female": str(total[1])},
    ]


def test_cross_check():
    cross_check(_age_records((1, 2, 3)), _population_records((1, 2, 3)))
    with pytest.raises(ValueError, match="値が違う"):
        cross_check(_age_records((1, 2, 3)), _population_records((1, 3, 4)))
    # 総数も秘匿（空）の町丁は比べない
    age = _age_records((1, 2, 3))
    age[2] |= {"population_total": "", "population_male": "", "population_female": ""}
    cross_check(age, _population_records((1, 2, 3)))
    # 行が片方にしかない
    with pytest.raises(ValueError, match="年齢別だけ"):
        cross_check(_age_records((1, 2, 3)), _population_records((1, 2, 3))[:1])


def test_select_points():
    points = [date(2014, 1, 31), date(2014, 12, 31), date(2015, 12, 31), date(2016, 12, 31), date(2016, 11, 30), date(2017, 3, 31)]
    assert _select_points(points) == [
        date(2014, 1, 31),
        date(2014, 12, 31),
        date(2015, 12, 31),
        date(2016, 12, 31),
        date(2017, 3, 31),
    ]


def test_select_points_include_latest_and_tie_goes_earlier():
    # 1 月 1 日から前後に同じ日数のときは早いほう。最新の時点は 1 月 1 日に近くなくても入る
    points = [date(2019, 12, 2), date(2020, 1, 31), date(2020, 3, 1)]
    assert _select_points(points) == [date(2019, 12, 2), date(2020, 3, 1)]


def test_select_points_far_from_january_are_dropped():
    points = [date(2020, 4, 1), date(2020, 12, 31), date(2021, 6, 30), date(2021, 7, 1)]
    selected = _select_points(points)
    assert date(2020, 12, 31) in selected
    assert date(2021, 7, 1) in selected  # 最新
    assert date(2021, 6, 30) not in selected


def _package(name: str, title: str, resources: list[tuple[str, str]], license_id: str = "cc-by", fmt: str = "XLSX") -> dict:
    return {
        "name": name,
        "title": title,
        "license_id": license_id,
        "private": False,
        "state": "active",
        "resources": [{"name": n, "url": u, "format": fmt} for n, u in resources],
    }


def test_listing_population_and_age():
    packages = [
        _package(
            "toukei02-r6",
            "富山市町丁別人口・世帯集計表（令和6年）",
            [("町丁別人口・世帯集計表（令和６年１２月末現在）", "https://example.test/a.xlsx")],
        ),
        _package(
            "age-toyama",
            "町丁別・年齢別人口（富山地域）.xlsx",
            [
                ("令和6年3月末現在（その1）", "https://example.test/b1.xlsx"),
                ("令和６年３月末現在（その２）", "https://example.test/b2.xlsx"),
            ],
        ),
        _package(
            "age-other",
            "町丁別・年齢別人口（大沢野・大山・八尾・婦中・山田・細入地域）.xlsx",
            [("令和6年3月末現在", "https://example.test/c.xlsx")],
        ),
        _package("other", "町丁別人口（PDF）", [("x", "https://example.test/x.pdf")], license_id="other"),
    ]
    population, age = listing(packages)
    assert list(population) == [date(2024, 12, 31)]
    assert population[date(2024, 12, 31)][0]["page"].endswith("/dataset/toukei02-r6")
    assert sorted(i["part"] for i in age[date(2024, 3, 31)]) == ["その他", "富山地域1", "富山地域2"]
    assert [i["part"] for i in tp._age_files(age, date(2024, 3, 31))] == ["富山地域1", "富山地域2", "その他"]


def test_listing_stops_when_license_is_not_cc_by():
    packages = [
        _package(
            "toukei02-r6",
            "富山市町丁別人口・世帯集計表（令和6年）",
            [("町丁別人口・世帯集計表（令和６年１２月末現在）", "https://example.test/a.xlsx")],
            license_id="cc-by-nc",
        )
    ]
    with pytest.raises(RuntimeError, match="ライセンス"):
        listing(packages)


def test_listing_stops_when_a_date_is_unreadable():
    packages = [
        _package("toukei02-r6", "富山市町丁別人口・世帯集計表（令和6年）", [("町丁別人口・世帯集計表", "https://example.test/a.xlsx")])
    ]
    with pytest.raises(RuntimeError, match="日付が読めません"):
        listing(packages)


def test_age_files_stop_when_a_part_is_missing():
    files = {AGE_DATE: [{"url": "u", "page": "p", "name": "n", "part": "富山地域1"}, {"url": "v", "page": "p", "name": "n", "part": "その他"}]}
    with pytest.raises(RuntimeError, match="3 つそろいません"):
        tp._age_files(files, AGE_DATE)


def test_one_stops_when_two_files_share_a_date():
    files = {AS_OF: [{"url": "a"}, {"url": "b"}]}
    with pytest.raises(RuntimeError, match="2 件"):
        _one(files, AS_OF)


def test_check_terms():
    _check_terms(
        "<p>クリエイティブ・コモンズ・ライセンス（以下「CCライセンス」という。）の表示4.0国際"
        "（https://creativecommons.org/licenses/by/4.0/legalcode.ja）</p>"
    )
    with pytest.raises(RuntimeError, match="利用規約"):
        _check_terms("<p>利用規約</p>")


def test_label_date_and_number():
    assert _label_date("令和８年１１月末") == date(2026, 11, 30)
    assert _label_date("平成17年4月1日現在") == date(2005, 4, 1)
    assert _label_date("平成元年3月末") == date(1989, 3, 31)
    assert _label_date("町名") is None
    assert _number(" 1,234 ") == "1234"
    assert _number(None) == ""
    assert _number(12.0) == "12"
    with pytest.raises(ValueError):
        _number("1.5")
    with pytest.raises(ValueError):
        _number("×")


def test_download_writes_ndjson_with_source_urls(tmp_path: Path, monkeypatch):
    """取得の入口が、API の一覧・ファイル・利用規約を取って、3 つの NDJSON を書く。"""
    import json

    population_url = "https://example.test/dataset/p/resource/r1/download/shukei2412.xlsx"
    age_urls = [
        "https://example.test/dataset/a/resource/r2/download/tyotyonenrei2403-1.xlsx",
        "https://example.test/dataset/a/resource/r3/download/tyotyonenrei2403-2.xlsx",
        "https://example.test/dataset/b/resource/r4/download/tyotyonenrei2403-3.xlsx",
    ]
    packages = [
        _package("p", "富山市町丁別人口・世帯集計表（令和6年）", [("町丁別人口・世帯集計表（令和６年１２月末現在）", population_url)]),
        _package(
            "a",
            "町丁別・年齢別人口（富山地域）.xlsx",
            [("令和6年3月末現在（その1）", age_urls[0]), ("令和6年3月末現在（その2）", age_urls[1])],
        ),
        _package("b", "町丁別・年齢別人口（大沢野・大山・八尾・婦中・山田・細入地域）.xlsx", [("令和6年3月末現在", age_urls[2])]),
    ]
    population_book = _book(_population_rows())
    blocks = _age_blocks()
    # 3 ファイルに分ける。富山地域の 2 ファイル（町丁 1 つ、町丁 1 つと地区・地域）とほかの 1 ファイル（市）
    files = {
        population_url: population_book,
        age_urls[0]: _book(_age_sheet(blocks[:1])),
        age_urls[1]: _book(_age_sheet(blocks[1:4])),
        age_urls[2]: _book(_age_sheet(blocks[4:])),
    }
    monkeypatch.setattr(tp, "_api_packages", lambda: packages)
    monkeypatch.setattr(tp, "_get_retrying", lambda url: "<p>クリエイティブ・コモンズ・ライセンス 表示4.0 https://creativecommons.org/licenses/by/4.0/</p>".encode())
    monkeypatch.setattr(tp, "_get", lambda url: files[url])
    monkeypatch.setattr(tp, "REQUEST_INTERVAL", 0)
    tp.download_town_population(str(tmp_path))

    population = [json.loads(line) for line in (tmp_path / "town_population.ndjson").read_text().splitlines()]
    age = [json.loads(line) for line in (tmp_path / "town_population_by_age.ndjson").read_text().splitlines()]
    source = [json.loads(line) for line in (tmp_path / "source.ndjson").read_text().splitlines()]
    assert len(population) == 5
    assert {r["source_url"] for r in population} == {population_url}
    assert len(age) == 103 * 5
    assert {r["source_url"] for r in age} == set(age_urls)
    assert [(s["kind"], s["as_of_date"], s["row_count"]) for s in source] == [
        ("population", "2024-12-31", 5),
        ("age", "2024-03-31", 103),
        ("age", "2024-03-31", 309),
        ("age", "2024-03-31", 103),
    ]
