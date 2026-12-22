"""福岡市の公称町別の世帯数と人口（月末の Excel、9月末の CSV と Excel）の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines.town_population import (
    AGE_GROUPS,
    WARD_CODES,
    _band_label,
    _label_date,
    _number,
    _order,
    _order_ages,
    _parse_csv,
    _parse_month_sheet,
    _parse_transposed_sheets,
    _parse_ward_sheet,
    _record,
    _resource_year,
    _split_region,
    _ward_name,
)

URL = "https://example.test/file"


def test_resource_year_reads_the_western_year_or_the_era():
    assert _resource_year("令和5年（2023年）１月末～12月末") == 2023
    assert _resource_year("令和8年（2026年）9月末現在") == 2026
    assert _resource_year("平成30年9月末現在") == 2018
    assert _resource_year("令和元年（2019年）９月末現在") == 2019
    with pytest.raises(ValueError):
        _resource_year("年一括ファイル")


def test_label_date_reads_serials_and_era_labels():
    assert _label_date(38383.0) == date(2005, 1, 31)
    assert _label_date("平成16年2月29日現在") == date(2004, 2, 29)
    assert _label_date("平成20年1月末") == date(2008, 1, 31)
    assert _label_date("令和5年12月末現在") == date(2023, 12, 31)
    assert _label_date("平成31年4月末現在") == date(2019, 4, 30)
    assert _label_date("令和元年5月末現在") == date(2019, 5, 31)
    with pytest.raises(ValueError):
        _label_date("世帯数")


def test_number_accepts_floats_fullwidth_digits_and_dashes():
    assert _number(86805.0) == "86805"
    assert _number("１，２３４") == "1234"
    assert _number(None) == ""
    assert _number("-") == ""
    with pytest.raises(ValueError):
        _number("x")


def test_ward_name_reads_the_ward_rows_of_every_layout():
    assert _ward_name("**  東\u3000区") == "東区"
    assert _ward_name("東\u3000区\u3000計") == "東区"
    assert _ward_name("博多区計") == "博多区"
    assert _ward_name("西\u3000区") == "西区"
    assert _ward_name("箱崎１丁目") is None
    assert _ward_name("全\u3000市\u3000\u3000計") is None


def test_split_region_takes_the_ward_prefix_with_or_without_the_underscore():
    assert _split_region("東区_箱崎１丁目") == ("東区", "箱崎１丁目")
    assert _split_region("城南区鳥飼４丁目") == ("城南区", "鳥飼４丁目")
    assert _split_region("南区三苫７・８丁目") == ("南区", "三苫７・８丁目")
    with pytest.raises(ValueError):
        _split_region("福岡市箱崎")


def test_band_label_matches_the_age_groups():
    assert _band_label("0～4") == "0～4歳"
    assert _band_label("95～99") == "95～99歳"
    assert _band_label("100歳以上") == "100歳以上"
    assert [_band_label(label.removesuffix("歳")) for label, _, high in AGE_GROUPS if high] == [
        label for label, _, high in AGE_GROUPS if high
    ]
    assert AGE_GROUPS[0][0] == "0～4歳" and AGE_GROUPS[-1][0] == "100歳以上"


_MONTH_HEADER = [
    ["", "", 37011.0, "", "現在"],
    ["町丁字", "世帯数", "人口", "", ""],
    ["", "", "総数", "男", "女"],
]


def test_parse_month_sheet_reads_the_single_name_column_layout_and_skips_totals_and_the_summary():
    body = [
        [" 全\u3000市\u3000\u3000計", 30, 70, 30, 40],
        ["", "", "", "", ""],
        ["**  東\u3000区", 10, 20, 9, 11],
        ["大字勝馬\u3000\u3000\u3000\u3000", 4, 8, 3, 5],
        ["箱崎１丁目\u3000\u3000", 6, 12, 6, 6],
        ["**  博多区", 20, 50, 21, 29],
        ["博多駅前１丁目", 20, 50, 21, 29],
    ]
    rest = [[f"**  {ward}", 1, 1, 1, 0] for ward in ("中央区", "南区", "城南区", "早良区", "西区")]
    summary = [["区分", "", "", "", ""], ["**  東\u3000区", 10, 20, 9, 11]]

    # 7区がそろわないとエラー
    with pytest.raises(ValueError, match="区がそろいません"):
        _parse_month_sheet(_MONTH_HEADER + body + summary, date(2001, 4, 30), URL)

    notes = [["(うち 入部出張所管内)", "(8)", "(24)", "(11)", "(12)"]]
    parsed = _parse_month_sheet(_MONTH_HEADER + body + rest[:4] + notes + rest[4:] + summary, date(2001, 4, 30), URL)
    assert [(w, k, t) for w, k, t, _ in parsed[:5]] == [
        ("東区", "区", ""),
        ("東区", "町丁", "大字勝馬"),
        ("東区", "町丁", "箱崎１丁目"),
        ("博多区", "区", ""),
        ("博多区", "町丁", "博多駅前１丁目"),
    ]
    assert parsed[1][3] == [4, 8, 3, 5]
    assert len(parsed) == 10  # 区の合計の一覧（区分の下）は読まない


def test_parse_month_sheet_reads_the_layout_with_the_ward_in_its_own_column():
    header = [
        ["", "", "", 37894.0, "", "現在"],
        ["町丁字", "", "世帯数", "人口", "", ""],
        ["", "", "", "総数", "男", "女"],
    ]
    rows = header + [["", "", "", "", "", ""]]
    for ward in WARD_CODES:
        rows.append([f"{ward}\u3000計" if ward != "西区" else "**  西\u3000区", "", 5, 10, 4, 6])
        rows.append([ward, f"{ward[0]}１丁目", 5, 10, 4, 6])
    rows += [["", "区\u3000分", "世帯数", "人口(総数）", "男", "女"], ["", "東区", 5, 10, 4, 6]]
    parsed = _parse_month_sheet(rows, date(2003, 9, 30), URL)
    assert len(parsed) == 14
    assert parsed[0] == ("東区", "区", "", [5, 10, 4, 6])
    assert parsed[1] == ("東区", "町丁", "東１丁目", [5, 10, 4, 6])

    rows[7][0] = "東区"  # 博多区の中の行の区が違うと止まる
    with pytest.raises(ValueError, match="の中にありません"):
        _parse_month_sheet(rows, date(2003, 9, 30), URL)


def _ward_sheet(label, year=2023, ward="東\u3000区"):
    months = [f"令和{year - 2018}年{m}月末現在" if label else m for m in range(1, 13)]
    header = [
        ["令和５年 公称町別 世帯数及び人口（日本人のみ）"] + [None] * 48,
        ["区\u3000分"] + [x for m in months for x in (m, None, None, None)],
        [None] + [x for _ in months for x in ("世帯数", "人     口", None, None)],
        [None] + [x for _ in months for x in (None, "総 数", "男", "女")],
    ]
    return header


def test_parse_ward_sheet_reads_twelve_months_side_by_side():
    rows = _ward_sheet(True)
    rows.append(["東\u3000区"] + [v for m in range(12) for v in (100 + m, 300 + m, 140, 160 + m)])
    rows.append([None] * 49)
    rows.append(["箱崎１丁目"] + [v for m in range(12) for v in (10 + m, 30 + m, 14, 16 + m)])
    rows.append(["新町"] + [None] * 8 + [v for m in range(2, 12) for v in (1, 2, 1, 1)])  # 1・2月はまだ無い
    rows.append(["※町名変更のお知らせ"] + [None] * 48)
    parsed = _parse_ward_sheet(rows, "東区", 2023)

    assert [d.month for d in parsed] == list(range(1, 13))
    assert parsed[date(2023, 2, 28)][0] == ("東区", "区", "", [101, 301, 140, 161])
    assert parsed[date(2023, 1, 31)][1] == ("東区", "町丁", "箱崎１丁目", [10, 30, 14, 16])
    assert [t for _, k, t, _ in parsed[date(2023, 1, 31)] if k == "町丁"] == ["箱崎１丁目"]
    assert [t for _, k, t, _ in parsed[date(2023, 3, 31)] if k == "町丁"] == ["箱崎１丁目", "新町"]


def test_parse_ward_sheet_fixes_a_typo_in_the_year_of_a_heading_but_not_in_the_month():
    rows = _ward_sheet(True)
    rows.append(["東\u3000区"] + [100] * 48)
    typo = [list(r) for r in rows]
    typo[1][1 + 4 * 4] = "令和4年5月末現在"  # 年の誤記
    assert date(2023, 5, 31) in _parse_ward_sheet(typo, "東区", 2023)

    wrong_month = [list(r) for r in rows]
    wrong_month[1][1 + 4 * 4] = "令和5年6月末現在"
    with pytest.raises(ValueError, match="月の見出し"):
        _parse_ward_sheet(wrong_month, "東区", 2023)


def test_parse_ward_sheet_stops_when_many_headings_have_another_year():
    rows = _ward_sheet(True)
    rows.append(["東\u3000区"] + [100] * 48)
    other = [list(r) for r in rows]
    for k in range(3):
        other[1][1 + 4 * k] = other[1][1 + 4 * k].replace("令和5年", "令和4年")
    with pytest.raises(ValueError, match="3 列の見出しの年"):
        _parse_ward_sheet(other, "東区", 2023)
    two = [list(r) for r in rows]
    for k in range(2):
        two[1][1 + 4 * k] = two[1][1 + 4 * k].replace("令和5年", "令和4年")
    assert len(_parse_ward_sheet(two, "東区", 2023)) == 12


def test_parse_ward_sheet_rejects_a_second_ward_row():
    rows = _ward_sheet(True)
    rows.append(["東\u3000区"] + [100] * 48)
    rows.append(["博多区"] + [100] * 48)
    with pytest.raises(ValueError, match="区の行が"):
        _parse_ward_sheet(rows, "東区", 2023)


def _csv_text(rows):
    columns = ["全国地方公共団体コード", "地域コード", "地方公共団体名", "調査年月日", "地域名", "総人口", "男性", "女性"]
    columns += [f"{label.replace('～', '-')}の{sex}" for label, _, _ in AGE_GROUPS for sex in ("男性", "女性")]
    columns += ["85歳以上の男性", "85歳以上の女性", "世帯数", "備考"]
    lines = [",".join(f'"{c}"' for c in columns)]
    for name, household, male, female, ages in rows:
        base = ["401307", "1", "福岡県福岡市", "2024-9-30", name, str(male + female), str(male), str(female)]
        lines.append(",".join(f'"{v}"' for v in base + ages + ["9", "9", str(household), ""]))
    return "\ufeff" + "\r".join(lines) + "\r"  # 改行が CR だけの CSV


def test_parse_csv_makes_one_row_per_age_group_and_a_total_row(tmp_path):
    ages = [str(i % 3) for i in range(len(AGE_GROUPS) * 2)]
    male = sum(int(a) for a in ages[0::2])
    female = sum(int(a) for a in ages[1::2])
    path = tmp_path / "age.csv"
    path.write_text(_csv_text([("東区_箱崎１丁目", 7, male, female, ages)]), encoding="utf-8", newline="")

    as_of, towns, rows = _parse_csv(path, URL)

    assert as_of == date(2024, 9, 30)
    assert towns == [("東区", "町丁", "箱崎１丁目", ["7", str(male + female), str(male), str(female)])]
    assert len(rows) == 1 + len(AGE_GROUPS)
    assert rows[0]["age_group"] == "総数"
    assert (rows[0]["age_from"], rows[0]["age_to"]) == ("", "")
    assert rows[0]["population_total"] == str(male + female)
    assert rows[1]["age_group"] == "0～4歳"
    assert (rows[1]["age_from"], rows[1]["age_to"]) == ("0", "4")
    assert rows[1]["population_male"] == ages[0]
    assert rows[1]["population_total"] == str(int(ages[0]) + int(ages[1]))
    assert rows[-1]["age_group"] == "100歳以上"
    assert rows[-1]["age_to"] == ""
    assert sum(int(r["population_total"]) for r in rows[1:]) == int(rows[0]["population_total"])


def test_parse_csv_reads_suppressed_ages_as_empty_and_keeps_the_total(tmp_path):
    ages = ["x"] * (len(AGE_GROUPS) * 2)
    path = tmp_path / "age.csv"
    path.write_text(_csv_text([("東区箱崎ふ頭２丁目", 1, 3, 4, ages)]), encoding="utf-8", newline="")

    _, _, rows = _parse_csv(path, URL)

    assert rows[0]["population_total"] == "7"
    assert {r["population_total"] for r in rows[1:]} == {""}
    assert {r["population_male"] for r in rows[1:]} == {""}


def test_parse_csv_rejects_a_town_that_appears_twice(tmp_path):
    ages = ["0"] * (len(AGE_GROUPS) * 2)
    path = tmp_path / "age.csv"
    path.write_text(
        _csv_text([("東区_箱崎１丁目", 1, 0, 0, ages), ("東区_箱崎１丁目", 1, 0, 0, ages)]), encoding="utf-8", newline=""
    )
    with pytest.raises(ValueError, match="2行あります"):
        _parse_csv(path, URL)


def _transposed_sheet(towns, ward_rows=None):
    """町丁が3列ずつ横に並び、年齢の階級が縦に並ぶ表（1996〜2003年の Excel）を1枚、行のリストで作る。"""
    rows = [[None] * 13 for _ in range(1)]
    rows[0][11] = 35338.0
    for start in range(0, len(towns), 4):
        chunk = towns[start : start + 4]
        header = ["年\u3000齢"] + [x for name, _ in chunk for x in (name, "", "")] + [""] * (12 - 3 * len(chunk))
        total = ["", *[x for _ in chunk for x in ("総数", "男", "女")]]
        household = ["世帯数", *[x for _, h in chunk for x in (h, "-", "-")]]
        population = ["人口総数", *[x for _, h in chunk for x in (30, 14, 16)]]
        rows += [header, total, household, population]
        for label, _, _ in AGE_GROUPS:
            text = label.removesuffix("歳") if "以上" not in label else label
            rows.append([text, *[x for _ in chunk for x in (30 // len(AGE_GROUPS) or 1, 1, 1)]])
        rows += [["（再掲）"], ["0～14"], ["15～64"], ["65歳以上"], [""]]
    return rows


def test_parse_transposed_reads_blocks_and_skips_a_town_listed_again_at_the_end():
    sheets = [
        (ward[:-1], _transposed_sheet([(f"{ward[0]}町", 5), (f"{ward[0]}町２", 6), (f"{ward[0]}町３", 7), (f"{ward[0]}町４", 8), (f"{ward[0]}町５", 9)]))
        for ward in WARD_CODES
    ]
    # 東区のシートの終わりに、前の表と同じ町（東町）をもう一度載せる
    sheets[0] = ("東", sheets[0][1] + _transposed_sheet([("東町", 99)])[1:])

    as_of, towns, ages = _parse_transposed_sheets(sheets, 1996, URL)

    assert as_of == date(1996, 9, 30)
    assert len(towns) == 7 * 5
    assert towns[0] == ("東区", "町丁", "東町", [5, 30, 14, 16])
    assert len({(w, t) for w, _, t, _ in towns}) == len(towns)
    first = [r for r in ages if r["city_and_county"] == "東区" and r["street_address"] == "東町"]
    assert [r["age_group"] for r in first] == ["総数"] + [label for label, _, _ in AGE_GROUPS]
    assert first[0]["population_total"] == "30"
    assert first[1]["population_total"] == "1"


def test_parse_transposed_skips_repeated_towns_only_in_higashi_ward():
    sheets = [(ward[:-1], _transposed_sheet([("あ町", 1), ("い町", 2)])) for ward in WARD_CODES]
    sheets[1] = ("博多", sheets[1][1] + _transposed_sheet([("あ町", 9)])[1:])
    with pytest.raises(ValueError, match="2か所にあります"):
        _parse_transposed_sheets(sheets, 1996, URL)


def test_parse_transposed_rejects_a_missing_ward_and_a_changed_age_row():
    sheets = [(ward[:-1], _transposed_sheet([("あ町", 1)])) for ward in list(WARD_CODES)[:6]]
    with pytest.raises(ValueError, match="7区がそろいません"):
        _parse_transposed_sheets(sheets, 1996, URL)

    sheets = [(ward[:-1], _transposed_sheet([("あ町", 1)])) for ward in WARD_CODES]
    sheets[0][1][5][0] = "5～10"
    with pytest.raises(ValueError, match="年齢の階級が想定と違います"):
        _parse_transposed_sheets(sheets, 1996, URL)


def test_order_numbers_rows_within_each_date():
    records = [
        _record(date(2020, 2, 29), "東区", "区", "", [1, 2, 3, 4], URL),
        _record(date(2020, 1, 31), "東区", "区", "", [1, 2, 3, 4], URL),
        _record(date(2020, 1, 31), "東区", "町丁", "箱崎１丁目", [1, 2, 3, 4], URL),
    ]
    assert [(r["as_of_date"], r["row_order"]) for r in _order(records)] == [
        ("2020-01-31", 1),
        ("2020-01-31", 2),
        ("2020-02-29", 1),
    ]


def test_order_ages_numbers_towns_within_each_date():
    def row(day, town, group):
        return {"as_of_date": day, "city_and_county": "東区", "street_address": town, "age_group": group}

    records = [row("2020-09-30", "a", "総数"), row("2020-09-30", "a", "0-4歳"), row("2020-09-30", "b", "総数"), row("2019-09-30", "z", "総数")]
    assert [(r["as_of_date"], r["street_address"], r["row_order"]) for r in _order_ages(records)] == [
        ("2019-09-30", "z", 1),
        ("2020-09-30", "a", 1),
        ("2020-09-30", "a", 1),
        ("2020-09-30", "b", 2),
    ]


def test_record_has_the_standard_keys_and_text_numbers():
    record = _record(date(2023, 9, 30), "西区", "町丁", "大字今津", [12.0, 30, "-", 16], URL)
    assert record == {
        "year": "2023",
        "as_of_date": "2023-09-30",
        "row_order": 0,
        "city_code": "40137",
        "city_and_county": "西区",
        "row_type": "町丁",
        "street_address": "大字今津",
        "household_total": "12",
        "population_total": "30",
        "population_male": "",
        "population_female": "16",
        "source_url": URL,
    }
