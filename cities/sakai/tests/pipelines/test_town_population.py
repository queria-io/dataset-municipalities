"""堺市「町丁別世帯数・人口」「町丁別年齢別人口」の取得処理のテスト。"""

import zipfile
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    LICENSE_SENTENCE,
    WARD_CODES,
    _check_page,
    _int,
    _label_date,
    _listing,
    _number,
    _select_points,
    _town_name,
    _Zip,
    parse_age,
    parse_population,
)

WARDS = list(WARD_CODES)
URL = "https://example.test/H18.12_CTBSTJ.zip"
AGE_URL = "https://example.test/H18.12_CTBNBJ.zip"
AS_OF = date(2006, 12, 31)
LABEL = "平成18年12月末現在"


def _save_zip(tmp_path: Path, name: str, sheets: dict[str, list[list]]) -> _Zip:
    """区ごとの xlsx を、堺市の zip と同じ「<フォルダ>_<区>/<ファイル>」の形で入れた zip。"""
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        for ward, rows in sheets.items():
            wb = openpyxl.Workbook()
            ws = wb.active
            for row in rows:
                ws.append(row)
            book = tmp_path / f"{ward}.xlsx"
            wb.save(book)
            z.writestr(f"町丁別_{ward}/{ward}.xlsx", book.read_bytes())
    return _Zip(path, name)


def _population_sheet(
    left: list[tuple], right: list[tuple] = (), label: str = LABEL
) -> list[list]:
    """題名の行、見出し 2 行、左の段・右の段の行（町丁名・世帯数・総数・男・女）の 1 ページ。"""
    rows = [
        [
            "町丁別人口・世帯数統計表",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            label,
        ]
    ]
    rows.append(
        ["町丁名", "世帯数", "人口", None, None, "町丁名", "世帯数", "人口", None, None]
    )
    rows.append([None, None, "総数", "男", "女", None, None, "総数", "男", "女"])
    for k in range(max(len(left), len(right))):
        row = list(left[k]) if k < len(left) else [None] * 5
        row += list(right[k]) if k < len(right) else [None] * 5
        rows.append(row)
    return rows


def _entry(name: str, households: int, male: int, female: int) -> tuple:
    return (name, households, male + female, male, female)


def _wards(extra: dict[str, list[list]] | None = None) -> dict[str, list[list]]:
    """どの区も、区の合計の行と町丁 1 行だけのシート。extra の区は差し替える。"""
    sheets = {
        ward: _population_sheet(
            [_entry(ward, 10, 12, 13), _entry(f"{ward[0]}町", 10, 12, 13)]
        )
        for ward in WARDS
    }
    sheets.update(extra or {})
    return sheets


def test_number_accepts_floats_text_and_blank_cells():
    assert _number(86805.0) == "86805"
    assert _number("1,866") == "1866"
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
    assert _town_name("浅香山町　１丁") == "浅香山町1丁"
    assert _town_name("北余部西１丁目") == "北余部西1丁目"
    assert _town_name("南三国ヶ丘町6丁") == "南三国ヶ丘町6丁"
    assert _town_name("三国ケ丘御幸通") == "三国ケ丘御幸通"
    with pytest.raises(ValueError):
        _town_name("\ue001町")


def test_label_date_gives_the_month_end():
    assert _label_date("令和08年11月末現在", "x") == date(2026, 11, 30)
    assert _label_date("平成18年01月末現在", "x") == date(2006, 1, 31)
    assert _label_date("令和元年12月末現在", "x") == date(2019, 12, 31)
    with pytest.raises(ValueError):
        _label_date("平成18年01月", "x")


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    points = [
        date(2006, 1, 31),
        date(2006, 2, 28),
        date(2006, 12, 31),
        date(2007, 3, 31),
        date(2007, 11, 30),
    ]
    assert _select_points(points) == [
        date(2006, 1, 31),
        date(2006, 12, 31),
        date(2007, 11, 30),
    ]


def test_select_points_prefers_the_earlier_point_when_two_are_equally_near():
    assert _select_points([date(2019, 12, 31), date(2020, 1, 2)])[0] == date(
        2019, 12, 31
    )
    assert date(2020, 1, 1) in _select_points(
        [date(2019, 12, 31), date(2020, 1, 1), date(2020, 1, 2)]
    )


def test_select_points_drops_a_year_whose_nearest_point_is_over_183_days_away():
    assert _select_points([date(2000, 3, 31), date(2002, 3, 31)]) == [
        date(2000, 3, 31),
        date(2002, 3, 31),
    ]


def test_parse_population_reads_ward_total_towns_and_chome_groups(tmp_path):
    sakai = [
        _entry("堺区", 100, 60, 60),
        _entry("宿院町西", 10, 5, 5),
        _entry("浅香山町　１丁", 3, 2, 2),
        _entry("浅香山町　２丁", 4, 3, 3),
        _entry("　　　　　計", 7, 5, 5),
        _entry("日置荘北町", 1, 1, 0),
    ]
    right = [
        _entry("日置荘西町", 2, 1, 1),
        _entry("日置荘西町　１丁", 1, 1, 0),
        _entry("日置荘西町　２丁", 1, 0, 1),
        _entry("　　　　　計", 4, 2, 2),
        _entry("築港新町１丁", 5, 4, 4),
        _entry("築港新町２丁", 5, 5, 5),
    ]
    book = _save_zip(
        tmp_path, "p.zip", _wards({"堺区": _population_sheet(sakai, right)})
    )
    rows = [
        r for r in parse_population(AS_OF, URL, book) if r["city_and_county"] == "堺区"
    ]
    assert [(r["row_type"], r["street_address"]) for r in rows] == [
        ("区", ""),
        ("町丁目", "宿院町西"),
        ("町丁目", "浅香山町"),
        ("丁目", "浅香山町1丁"),
        ("丁目", "浅香山町2丁"),
        ("町丁目", "日置荘北町"),
        ("町丁目", "日置荘西町"),
        ("丁目", "日置荘西町(丁目なし)"),
        ("丁目", "日置荘西町1丁"),
        ("丁目", "日置荘西町2丁"),
        ("町丁目", "築港新町1丁"),
        ("町丁目", "築港新町2丁"),
    ]
    ward = rows[0]
    assert (
        ward["city_code"],
        ward["year"],
        ward["as_of_date"],
        ward["source_url"],
    ) == ("27141", "2006", "2006-12-31", URL)
    assert (
        ward["household_total"],
        ward["population_total"],
        ward["population_male"],
        ward["population_female"],
    ) == ("100", "120", "60", "60")
    assert [r["row_order"] for r in rows] == list(range(1, 13))
    parent = rows[2]
    assert (parent["household_total"], parent["population_total"]) == ("7", "10")
    # 「計」が丁目の行だけの和のときは、丁目に入らない行は作らない
    assert not any(r["street_address"] == "浅香山町(丁目なし)" for r in rows)
    assert {r["city_code"] for r in parse_population(AS_OF, URL, book)} == set(
        WARD_CODES.values()
    )


def test_parse_population_reads_the_second_page_after_the_first(tmp_path):
    page1 = _population_sheet([_entry("堺区", 10, 6, 6), _entry("A町", 5, 3, 3)])
    page2 = _population_sheet([_entry("B町", 5, 3, 3)])
    book = _save_zip(tmp_path, "p.zip", _wards({"堺区": page1 + page2}))
    names = [
        r["street_address"]
        for r in parse_population(AS_OF, URL, book)
        if r["city_and_county"] == "堺区"
    ]
    assert names == ["", "A町", "B町"]


def test_parse_population_stops_when_the_total_does_not_match_the_chome_rows(tmp_path):
    rows = [
        _entry("堺区", 10, 6, 6),
        _entry("浅香山町１丁", 3, 2, 2),
        _entry("　　計", 9, 9, 9),
    ]
    book = _save_zip(tmp_path, "p.zip", _wards({"堺区": _population_sheet(rows)}))
    with pytest.raises(ValueError, match="計"):
        parse_population(AS_OF, URL, book)


def test_parse_population_stops_when_the_sheet_date_differs(tmp_path):
    book = _save_zip(
        tmp_path,
        "p.zip",
        _wards(
            {
                "堺区": _population_sheet(
                    [_entry("堺区", 1, 1, 1)], label="平成18年11月末現在"
                )
            }
        ),
    )
    with pytest.raises(ValueError, match="時点"):
        parse_population(AS_OF, URL, book)


def test_parse_population_stops_when_the_header_moves(tmp_path):
    sheet = _population_sheet([_entry("堺区", 1, 1, 1)])
    sheet[1][1] = "人口"
    book = _save_zip(tmp_path, "p.zip", _wards({"堺区": sheet}))
    with pytest.raises(ValueError, match="世帯数"):
        parse_population(AS_OF, URL, book)


def test_parse_population_stops_on_a_duplicated_town_or_a_blank_value(tmp_path):
    duplicated = _population_sheet(
        [_entry("堺区", 10, 6, 6), _entry("A町", 5, 3, 3), _entry("A町", 5, 3, 3)]
    )
    with pytest.raises(ValueError, match="2 行|行あります"):
        parse_population(
            AS_OF, URL, _save_zip(tmp_path, "p.zip", _wards({"堺区": duplicated}))
        )
    blank = _population_sheet([_entry("堺区", 10, 6, 6), ("A町", 5, None, 3, 3)])
    with pytest.raises(ValueError, match="空欄"):
        parse_population(
            AS_OF, URL, _save_zip(tmp_path, "q.zip", _wards({"堺区": blank}))
        )


def test_parse_population_stops_when_the_first_row_is_not_the_ward(tmp_path):
    sheet = _population_sheet([_entry("A町", 5, 3, 3)])
    with pytest.raises(ValueError, match="区の合計"):
        parse_population(
            AS_OF, URL, _save_zip(tmp_path, "p.zip", _wards({"堺区": sheet}))
        )


def test_zip_stops_when_a_ward_is_missing(tmp_path):
    sheets = _wards()
    del sheets["北区"]
    with pytest.raises(ValueError, match="区がそろいません"):
        _save_zip(tmp_path, "p.zip", sheets)


def _age_block(
    towns: list[tuple[str, list[int] | None, tuple[int, int, int]]],
    label: str = LABEL,
    labels: bool = True,
) -> list[list]:
    """4 町丁までの 1 ブロック。towns は (名前, 0〜100 歳以上の総数・男・女の和で数える 101 個の総数、(総数・男・女の総数の行))。
    年齢の値が None の町丁は、年齢別の値を空欄にする。男女は総数を半々にして、奇数のときは男に 1 足す。"""
    title = ["町丁別年齢別人口統計表"] + [None] * 11 + [label]
    head = ["年齢"]
    sex = [None]
    for name, _, _ in towns:
        head += [name, None, None]
        sex += ["総数", "男", "女"] if labels else [None, None, None]
    ages = []
    for age in list(range(100)) + ["100以上"]:
        row = [age if age != "100以上" else "100以上"]
        for _, values, _ in towns:
            if values is None:
                row += [None, None, None]
            else:
                n = values[age if age != "100以上" else 100]
                row += [n, n - n // 2, n // 2]
        ages.append(row)
    total = ["総数"]
    for _, _, t in towns:
        total += list(t)
    return [title, head, sex, *ages, total, [None], ["0-4"], [None], [None]]


def _counts(each: int = 1) -> list[int]:
    return [each] * 101


def _age_wards(
    extra: dict[str, list[list]] | None = None, town: str = "A町"
) -> dict[str, list[list]]:
    sheets = {ward: _age_block([(town, _counts(), (101, 51, 50))]) for ward in WARDS}
    sheets.update(extra or {})
    return sheets


def _population_records(towns: dict[str, list[tuple[str, str]]]) -> list[dict]:
    return [
        {"row_type": row_type, "city_and_county": ward, "street_address": name}
        for ward, entries in towns.items()
        for row_type, name in entries
    ]


def _all(entries: list[tuple[str, str]]) -> dict[str, list[tuple[str, str]]]:
    return {ward: list(entries) for ward in WARDS}


def test_parse_age_reads_total_and_single_years(tmp_path):
    book = _save_zip(tmp_path, "a.zip", _age_wards())
    rows = parse_age(
        AS_OF, AGE_URL, book, _population_records(_all([("町丁目", "A町")]))
    )
    sakai = [r for r in rows if r["city_and_county"] == "堺区"]
    assert len(sakai) == 102
    assert (
        sakai[0]["age_group"],
        sakai[0]["age_from"],
        sakai[0]["age_to"],
        sakai[0]["population_total"],
    ) == ("総数", "", "", "101")
    assert (
        sakai[1]["age_group"],
        sakai[1]["age_from"],
        sakai[1]["age_to"],
        sakai[1]["population_total"],
    ) == ("0歳", "0", "0", "1")
    assert (sakai[-1]["age_group"], sakai[-1]["age_from"], sakai[-1]["age_to"]) == (
        "100歳以上",
        "100",
        "",
    )
    assert {r["row_type"] for r in rows} == {"町丁目"}
    assert sakai[0]["source_url"] == AGE_URL
    assert [r["row_order"] for r in rows if r["age_group"] == "総数"] == list(
        range(1, 8)
    )


def test_parse_age_uses_the_row_type_and_the_residual_name_of_the_population_table(
    tmp_path,
):
    sheets = _age_wards(
        {
            "堺区": _age_block(
                [
                    ("日置荘西町", _counts(), (101, 51, 50)),
                    ("浅香山町1丁", _counts(2), (202, 101, 101)),
                ]
            )
        }
    )
    population = _population_records(
        {
            **_all([("町丁目", "A町")]),
            "堺区": [
                ("町丁目", "日置荘西町"),
                ("丁目", "日置荘西町(丁目なし)"),
                ("丁目", "日置荘西町1丁"),
                ("町丁目", "浅香山町"),
                ("丁目", "浅香山町1丁"),
            ],
        }
    )
    rows = parse_age(AS_OF, AGE_URL, _save_zip(tmp_path, "a.zip", sheets), population)
    towns = [
        (r["row_type"], r["street_address"])
        for r in rows
        if r["city_and_county"] == "堺区" and r["age_group"] == "総数"
    ]
    assert towns == [("丁目", "日置荘西町(丁目なし)"), ("丁目", "浅香山町1丁")]


def test_parse_age_does_not_make_rows_for_towns_whose_values_are_blank(tmp_path):
    sheets = _age_wards(
        {
            "堺区": _age_block(
                [
                    ("※戎島町5丁", None, (3, 1, 2)),
                    ("戎島町4丁", _counts(), (101, 51, 50)),
                ]
            )
        }
    )
    population = _population_records(
        {
            **_all([("町丁目", "A町")]),
            "堺区": [("丁目", "戎島町5丁"), ("丁目", "戎島町4丁")],
        }
    )
    rows = parse_age(AS_OF, AGE_URL, _save_zip(tmp_path, "a.zip", sheets), population)
    assert [
        r["street_address"]
        for r in rows
        if r["city_and_county"] == "堺区" and r["age_group"] == "総数"
    ] == ["戎島町4丁"]


def test_parse_age_stops_when_only_some_values_are_blank(tmp_path):
    values = _counts()
    block = _age_block([("A町", values, (101, 51, 50))])
    block[10][1] = None
    sheets = _age_wards({"堺区": block})
    with pytest.raises(ValueError, match="一部だけ"):
        parse_age(
            AS_OF,
            AGE_URL,
            _save_zip(tmp_path, "a.zip", sheets),
            _population_records(_all([("町丁目", "A町")])),
        )


def test_parse_age_stops_when_a_town_is_not_in_the_population_table(tmp_path):
    book = _save_zip(tmp_path, "a.zip", _age_wards(town="B町"))
    with pytest.raises(ValueError, match="人口の表にありません"):
        parse_age(AS_OF, AGE_URL, book, _population_records(_all([("町丁目", "A町")])))


def test_parse_age_stops_when_an_age_row_is_missing_or_the_header_labels_are_blank(
    tmp_path,
):
    block = _age_block([("A町", _counts(), (101, 51, 50))])
    del block[10]
    with pytest.raises(ValueError):
        parse_age(
            AS_OF,
            AGE_URL,
            _save_zip(tmp_path, "a.zip", _age_wards({"堺区": block})),
            _population_records(_all([("町丁目", "A町")])),
        )
    blank = _age_block([("A町", _counts(), (101, 51, 50))], labels=False)
    with pytest.raises(ValueError, match="総数・男・女"):
        parse_age(
            AS_OF,
            AGE_URL,
            _save_zip(tmp_path, "b.zip", _age_wards({"堺区": blank})),
            _population_records(_all([("町丁目", "A町")])),
        )


def test_parse_age_reads_a_town_whose_header_labels_are_blank_only_when_listed(
    tmp_path, monkeypatch
):
    blank = _age_block([("A町", _counts(), (101, 51, 50))], labels=False)
    sheets = _age_wards({"堺区": blank})
    population = _population_records(_all([("町丁目", "A町")]))
    monkeypatch.setitem(tp.AGE_LABEL_GAPS, AS_OF, [("堺区", "A町")])
    rows = parse_age(AS_OF, AGE_URL, _save_zip(tmp_path, "a.zip", sheets), population)
    assert len([r for r in rows if r["city_and_county"] == "堺区"]) == 102
    # 表の町丁が原典に無ければ止まる
    monkeypatch.setitem(tp.AGE_LABEL_GAPS, AS_OF, [("堺区", "A町"), ("堺区", "B町")])
    with pytest.raises(ValueError, match="対応表"):
        parse_age(AS_OF, AGE_URL, _save_zip(tmp_path, "b.zip", sheets), population)


def test_parse_age_applies_the_name_correction_table_only_to_the_listed_names(
    tmp_path, monkeypatch
):
    sheets = _age_wards(
        {"美原区": _age_block([("美原町北余部西1丁", _counts(), (101, 51, 50))])}
    )
    population = _population_records(
        {
            **_all([("町丁目", "A町")]),
            "美原区": [("町丁目", "美原町北余部西"), ("丁目", "美原町北余部西1丁目")],
        }
    )
    monkeypatch.setitem(
        tp.AGE_NAME_CORRECTIONS,
        AS_OF,
        {("美原区", "美原町北余部西1丁"): "美原町北余部西1丁目"},
    )
    rows = parse_age(AS_OF, AGE_URL, _save_zip(tmp_path, "a.zip", sheets), population)
    assert [
        r["street_address"]
        for r in rows
        if r["city_and_county"] == "美原区" and r["age_group"] == "総数"
    ] == ["美原町北余部西1丁目"]
    monkeypatch.setitem(
        tp.AGE_NAME_CORRECTIONS,
        AS_OF,
        {("美原区", "美原町北余部西9丁"): "美原町北余部西1丁目"},
    )
    with pytest.raises(ValueError, match="対応表"):
        parse_age(AS_OF, AGE_URL, _save_zip(tmp_path, "b.zip", sheets), population)


def test_parse_age_stops_on_a_duplicated_town(tmp_path):
    block = _age_block(
        [("A町", _counts(), (101, 51, 50)), ("A町", _counts(), (101, 51, 50))]
    )
    with pytest.raises(ValueError, match="行あります"):
        parse_age(
            AS_OF,
            AGE_URL,
            _save_zip(tmp_path, "a.zip", _age_wards({"堺区": block})),
            _population_records(_all([("町丁目", "A町")])),
        )


def _page(sentence: str = LICENSE_SENTENCE, notes: str = "", links: str = "") -> str:
    return f'<html><body><div id="CONT"><p>このページに掲載している各データ(PDF,excelファイル)は、{sentence}</p>{notes}{links}</div></body></html>'


def test_check_page_requires_the_license_sentence_and_only_the_zip_note():
    note = "<p>※各月末時点の全区のデータを1ファイルに圧縮(zip)しています。</p>"
    _check_page("https://example.test/p.html", _page(notes=note))
    with pytest.raises(RuntimeError, match="ありません"):
        _check_page(
            "https://example.test/p.html", _page(sentence="堺市オープンデータです。")
        )
    with pytest.raises(RuntimeError, match="ライセンスの例外"):
        _check_page(
            "https://example.test/p.html",
            _page(notes="<p>※この表は転載できません。</p>"),
        )


def test_listing_maps_each_month_end_to_its_zip_and_stops_on_a_license_change(
    monkeypatch,
):
    links = '<a href="p.files/H18.01_CTBSTJ.zip">a</a><a href="p.files/R08.11_CTBSTJ.zip">b</a>'
    monkeypatch.setattr(tp, "_text", lambda url: _page(links=links))
    found = _listing("https://example.test/dir/p.html", tp._POPULATION_ZIP)
    assert found == {
        date(2006, 1, 31): "https://example.test/dir/p.files/H18.01_CTBSTJ.zip",
        date(2026, 11, 30): "https://example.test/dir/p.files/R08.11_CTBSTJ.zip",
    }
    monkeypatch.setattr(
        tp, "_text", lambda url: _page(sentence="堺市オープンデータです。", links=links)
    )
    with pytest.raises(RuntimeError):
        _listing("https://example.test/dir/p.html", tp._POPULATION_ZIP)
    monkeypatch.setattr(
        tp,
        "_text",
        lambda url: _page(links=links + links.replace("p.files", "q.files")),
    )
    with pytest.raises(RuntimeError, match="複数"):
        _listing("https://example.test/dir/p.html", tp._POPULATION_ZIP)


def test_fetcher_retries_a_truncated_download(tmp_path, monkeypatch):
    import http.client
    import io

    path = tmp_path / "z.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("a.txt", "a")
    good = path.read_bytes()
    calls = []

    def fake_get(url):
        calls.append(url)
        if len(calls) < 3:
            raise http.client.IncompleteRead(b"x", 10)
        return good

    monkeypatch.setattr(tp, "_get", fake_get)
    monkeypatch.setattr(tp.time, "sleep", lambda seconds: None)
    fetcher = tp._Fetcher(tmp_path, 2000)
    result, status = fetcher.get(
        (date(2026, 11, 30), "https://example.test/R08.11_CTBSTJ.zip")
    )
    assert (status, len(calls)) == ("downloaded", 3)
    assert zipfile.ZipFile(io.BytesIO(result.read_bytes())).namelist() == ["a.txt"]
