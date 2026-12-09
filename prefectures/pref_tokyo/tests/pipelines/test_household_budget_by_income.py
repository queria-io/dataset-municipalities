"""都民のくらしむき 第3表（年間収入階級別）の CSV から階級 × 項目の行を取り出す処理のテスト。"""

import pytest

from pipelines.household_budget_by_income import (
    _annual_pages,
    _is_target,
    _item_name,
    _parse,
)

_CSV = """"項目","階層","大分類","中分類","小分類","項目名","都平均／実数（円）","都平均／構成比（％）","都平均／対前年増加率（％）","400万円未満／実数（円）","400万円未満／構成比（％）","1000万円以上／実数（円）","1000万円以上／構成比（％）"
"0","0","0","0","0","世帯数分布",10000,-,-,2306,-,2716,-
"0","0","0","0","0","平均年間収入（万円）",801,-,-,299,-,"1,435",-
"2","2","0","0","0","生計支出",369924,-,2.5,253023,-,"1,000",-
"2","3","0","0","0","消費支出",351556,100.0,2.9,242011,100.0,300000,100.0
"2","4","1","0","0","食料",104143,29.6,5.5,81801,33.8,90000,20.0
"2","5","1","1","0","穀類",8695,2.5,15.2,8198,3.4,7000,1.0
"2","3","0","0","0","土地家屋購入",18369,-,-5.6,11012,-,0,-
"2","3","0","0","0","（再掲）消費支出（除く住居等）1)",307908,87.6,2.1,216254,89.4,250000,80.0
"","","","","","","","","","","","",""
"東京都生計分析調査　令和 7年","","","","","","","","","","","",""
"第３表　年間収入階級別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―","","","","","","","","","","","",""
"""


def _by_key(records):
    return {(r["income_class"], r["item"]): r for r in records}


def test_parse_builds_item_path_from_levels():
    records = _by_key(_parse(_CSV, 2025))
    assert ("都平均", "生計支出／消費支出／食料／穀類") in records
    assert ("都平均", "生計支出／土地家屋購入") in records
    assert ("都平均", "生計支出／（再掲）消費支出（除く住居等）") in records
    # 階層0の項目は支出の項目の親にならない
    assert ("都平均", "生計支出") in records
    assert ("都平均", "平均年間収入／生計支出") not in records


def test_parse_splits_classes_and_measures():
    records = _by_key(_parse(_CSV, 2025))
    mean = records[("都平均", "生計支出／消費支出／食料")]
    assert mean == {
        "report_year": "2025",
        "income_class": "都平均",
        "item": "生計支出／消費支出／食料",
        "unit": "円",
        "value": "104143",
        "share": "29.6",
        "growth_rate": "5.5",
    }
    low = records[("400万円未満", "生計支出／消費支出／食料")]
    assert (low["value"], low["share"], low["growth_rate"]) == ("81801", "33.8", "")
    assert len(_parse(_CSV, 2025)) == 8 * 3


def test_parse_keeps_raw_strings_and_units():
    records = _by_key(_parse(_CSV, 2025))
    assert records[("1000万円以上", "平均年間収入")]["value"] == "1,435"
    assert records[("都平均", "平均年間収入")]["unit"] == "万円"
    assert records[("都平均", "世帯数分布")]["unit"] == "万分比"
    assert records[("都平均", "生計支出／土地家屋購入")]["share"] == "-"


def test_parse_rejects_unknown_header():
    with pytest.raises(ValueError, match="ヘッダー"):
        _parse(_CSV.replace("都平均／実数（円）", "都平均／金額（円）"), 2025)


def test_parse_rejects_missing_value_column():
    text = _CSV.replace("400万円未満／実数（円）", "400万円未満／構成比（％）")
    with pytest.raises(ValueError, match="実数"):
        _parse(text, 2025)


def test_parse_rejects_short_row():
    with pytest.raises(ValueError, match="列の数"):
        _parse(
            _CSV.replace(
                '"0","0","0","0","0","世帯数分布",10000,-,-,2306,-,2716,-',
                '"0","0","0","0","0","世帯数分布",10000',
            ),
            2025,
        )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("平均年間収入（万円）", ("平均年間収入", "万円")),
        ("平均年間収入(万円)", ("平均年間収入", "万円")),
        (
            "（再掲）消費支出（除く住居等）１）",
            ("（再掲）消費支出（除く住居等）", None),
        ),
        (
            "（再掲）消費支出（除く住居等）　１）",
            ("（再掲）消費支出（除く住居等）", None),
        ),
        ("（再掲）消費支出（除く住居等）1)", ("（再掲）消費支出（除く住居等）", None)),
        ("食料", ("食料", None)),
    ],
)
def test_item_name_normalizes_footnote_and_unit(raw, expected):
    assert _item_name(raw) == expected


def test_is_target_accepts_title_variants():
    import csv

    for title in (
        "第３表　年間収入階級別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
        "第３表　年間収入階級別１世帯当たり年平均１か月間の用途別生計支出　―　全　世　帯　―　",
        "第３表　年間収入階級別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―",
    ):
        assert _is_target(list(csv.reader([f'"{title}","",""'])))
    for title in (
        "第３表　生計支出７分位階層別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
        "第３表　年間収入階級別１世帯当たり年平均１か月間の収入と用途別生計支出　―勤労者世帯―",
    ):
        assert not _is_target(list(csv.reader([f'"{title}","",""'])))


def test_annual_pages_sorted_by_year():
    html = (
        '<a href="/seikei/2025/sb25q00000.htm">a</a>'
        '<a href="/seikei/2012/sb12q00000.htm">b</a>'
        '<a href="/seikei/2001/01qdks10000.htm">c</a>'
        '<a href="/seikei/2025/sb25q00000.htm">d</a>'
    )
    assert [year for year, _ in _annual_pages(html)] == [2012, 2025]
