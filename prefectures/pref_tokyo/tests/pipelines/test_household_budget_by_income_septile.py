"""都民のくらしむき 第4表（年間収入7分位階層別）の CSV から階層 × 項目の行を取り出す処理のテスト。"""

import csv

from pipelines.household_budget_by_income import _parse
from pipelines.household_budget_by_income_septile import _is_target

_CSV = """"項目","階層","大分類","中分類","小分類","項目名","都平均／実数（円）","都平均／構成比（％）","都平均／対前年増加率（％）","第1階層／実数（円）","第1階層／構成比（％）","第7階層／実数（円）","第7階層／構成比（％）"
"0","0","0","0","0","世帯数分布",10000,-,-,1429,-,1428,-
"0","0","0","0","0","平均年間収入(万円)",801,-,-,250,-,"1,700",-
"2","2","0","0","0","生計支出",369924,-,2.5,250000,-,520000,-
"2","3","0","0","0","消費支出",351556,100.0,2.9,240000,100.0,500000,100.0
"2","4","1","0","0","食料",104143,29.6,5.5,80000,33.3,130000,26.0
"","","","","","","","","","","","",""
"東京都生計分析調査　令和 7年","","","","","","","","","","","",""
"第４表　年間収入７分位階層別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―","","","","","","","","","","","",""
"""


def test_parse_puts_class_name_in_income_septile():
    records = _parse(_CSV, 2025, class_field="income_septile")
    assert len(records) == 5 * 3
    assert all("income_class" not in r for r in records)
    food = {
        r["income_septile"]: r
        for r in records
        if r["item"] == "生計支出／消費支出／食料"
    }
    assert set(food) == {"都平均", "第1階層", "第7階層"}
    assert (food["第1階層"]["value"], food["第1階層"]["share"]) == ("80000", "33.3")
    # 対前年増加率は都平均だけ
    assert food["都平均"]["growth_rate"] == "5.5"
    assert food["第7階層"]["growth_rate"] == ""
    income = {
        r["income_septile"]: r for r in records if r["item"] == "平均年間収入"
    }
    assert income["第7階層"]["unit"] == "万円"
    assert income["第7階層"]["value"] == "1,700"


def test_is_target_accepts_title_variants():
    for title in (
        "第４表　年間収入７分位階層別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
        "第４表　年間収入７分位階層別１世帯当たり年平均１か月間の用途別生計支出　―　全　世　帯　―　",
        "第４表　年間収入７分位階層別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―",
    ):
        assert _is_target(list(csv.reader([f'"{title}","",""'])))
    for title in (
        "第４表　年間収入７分位階層別１世帯当たり年平均１か月間の収入と用途別生計支出　―勤労者世帯―",
        "第２表　生計支出７分位階層別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
    ):
        assert not _is_target(list(csv.reader([f'"{title}","",""'])))
