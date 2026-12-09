"""東京の労働力 四半期平均の第3表から男女 × 四半期 × 区分の行を取り出す処理のテスト。"""

import csv

import pytest

from pipelines.labour_force_status_quarterly import (
    _csv_url,
    _parse,
    _title_is_table3,
)

# 2023年4〜6月期以降の表: 年平均の行と四半期の行が並び、対前年・対前年同期増減数が続く
_CSV = """年・期平均,西暦（年）,四半期,男女計／就業者数（千人）,男女計／就業者数／雇用者数／うち非正規の職員・従業員（千人）,男／就業者数（千人）
実数／令和６年,2024,,8400,2380,4490
実数／令和６年４～６月,2024,04～06,8435,2376,4510
実数／令和６年10～12月,2024,10～12,8462,…,-
対前年・対前年同期増減数／令和６年４～６月,2024,04～06,54,26,10
,,,,,
東京の労働力統計データ（令和７年４～６月期平均）,,,,,
第３表　従業上の地位別就業者数,,,,,
"""

# 2026年4〜6月期の表: 西暦と四半期の見出しが空
_CSV_BLANK_HEADERS = """年・期平均,,,男女計／就業者数（千人）
実数／令和８年１～３月,2026,01～03,8637
"""

# 2020年1〜3月期の表: 西暦と四半期の列が無く、男の見出しで「就業者数／」が省かれる
_CSV_NO_WESTERN_YEAR = """年・期,男女計／就業者数／自営業主数（千人）,男／自営業主数（千人）,男／うち正規の職員・従業員（千人）
実数／平成31年・令和元年10～12月平均,537,300,2500
実数／令和２年１～３月平均,587,310,2510
"""

# 2003年7〜9月期の表: 見出しに「数」が付かず、まだ公表されていない四半期は空欄
_CSV_OLD = """年・期,西暦(年),四半期,男女計／就業者（千人）,男女計／就業者／雇用者／うち常雇（千人）
実数／平成９年平均,1997,,6371,4843
実数／平成15年７～９月平均,2003,07～09,6439,5300
実数／平成15年10～12月平均,2003,10～12,,
"""


def test_parse_keeps_quarterly_actual_rows_only():
    records = _parse(_CSV, 2025, 2)

    # 四半期の実数の2行 × 3列。年平均の行・対前年同期増減数・表末尾の行は落ちる
    assert len(records) == 6
    assert {(r["year"], r["quarter"]) for r in records} == {("2024", "2"), ("2024", "4")}
    assert {(r["report_year"], r["report_quarter"]) for r in records} == {("2025", "2")}


def test_parse_keeps_item_and_raw_values():
    records = _parse(_CSV, 2025, 2)
    by_key = {(r["quarter"], r["sex"], r["item"]): r["value"] for r in records}

    assert by_key[("2", "男女計", "就業者数")] == "8435"
    assert by_key[("2", "男女計", "就業者数／雇用者数／うち非正規の職員・従業員")] == "2376"
    assert by_key[("2", "男", "就業者数")] == "4510"
    # 「…」「-」は原典の文字列のまま持つ。NULL にするのは dbt 側
    assert by_key[("4", "男女計", "就業者数／雇用者数／うち非正規の職員・従業員")] == "…"
    assert by_key[("4", "男", "就業者数")] == "-"


def test_parse_with_blank_year_and_quarter_headers():
    records = _parse(_CSV_BLANK_HEADERS, 2026, 2)

    assert [(r["year"], r["quarter"], r["value"]) for r in records] == [("2026", "1", "8637")]


def test_parse_without_western_year_column_keeps_abbreviated_items():
    records = _parse(_CSV_NO_WESTERN_YEAR, 2020, 1)

    assert [(r["year"], r["quarter"], r["sex"], r["item"], r["value"]) for r in records] == [
        ("2019", "4", "男女計", "就業者数／自営業主数", "537"),
        ("2019", "4", "男", "自営業主数", "300"),
        ("2019", "4", "男", "うち正規の職員・従業員", "2500"),
        ("2020", "1", "男女計", "就業者数／自営業主数", "587"),
        ("2020", "1", "男", "自営業主数", "310"),
        ("2020", "1", "男", "うち正規の職員・従業員", "2510"),
    ]


def test_parse_old_table_keeps_blank_unpublished_quarter():
    records = _parse(_CSV_OLD, 2003, 3)

    assert [(r["year"], r["quarter"], r["item"], r["value"]) for r in records] == [
        ("2003", "3", "就業者", "6439"),
        ("2003", "3", "就業者／雇用者／うち常雇", "5300"),
        ("2003", "4", "就業者", ""),
        ("2003", "4", "就業者／雇用者／うち常雇", ""),
    ]


def test_parse_rejects_mismatched_western_year():
    text = _CSV.replace("令和６年４～６月,2024", "令和６年４～６月,2023", 1)

    with pytest.raises(ValueError, match="西暦・四半期"):
        _parse(text, 2025, 2)


def test_parse_rejects_mismatched_parenthesized_year():
    text = _CSV_NO_WESTERN_YEAR.replace("令和２年１～３月平均", "令和２年(2021年)１～３月平均")

    with pytest.raises(ValueError, match="和暦と西暦"):
        _parse(text, 2020, 1)


def test_parse_rejects_unknown_header():
    text = _CSV.replace("男／就業者数（千人）", "男／就業者数", 1)

    with pytest.raises(ValueError, match="ヘッダー"):
        _parse(text, 2025, 2)


def test_parse_rejects_unknown_sex():
    text = _CSV.replace("男／就業者数", "外国人／就業者数", 1)

    with pytest.raises(ValueError, match="ヘッダー"):
        _parse(text, 2025, 2)


def test_parse_rejects_row_with_wrong_column_count():
    text = _CSV.replace("8435,2376,4510", "8435,2376", 1)

    with pytest.raises(ValueError, match="列の数"):
        _parse(text, 2025, 2)


def test_title_is_table3():
    assert _title_is_table3(list(csv.reader(_CSV.splitlines())))
    assert not _title_is_table3(list(csv.reader(["第２表　主な就業状態、男女別15歳以上人口,,"])))


def test_csv_url_dedupes_repeated_links():
    html = (
        '<a href="/roudou/2008/rd08gv0200.csv">CSV</a>'
        '<a href="/roudou/2008/rd08gv0300.csv">CSV</a>'
        '<a href="/roudou/2008/rd08gv0300.csv">CSV</a>'
    )

    assert (
        _csv_url("https://www.toukei.metro.tokyo.lg.jp/roudou/2008/rd08gd1000.htm", html)
        == "https://www.toukei.metro.tokyo.lg.jp/roudou/2008/rd08gv0300.csv"
    )


def test_csv_url_rejects_missing_link():
    with pytest.raises(RuntimeError, match="1つに決められません"):
        _csv_url("https://example.com/p.htm", '<a href="/a/rd08gv0100.csv">CSV</a>')
