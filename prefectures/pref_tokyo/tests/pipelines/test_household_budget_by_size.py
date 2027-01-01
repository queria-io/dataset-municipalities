"""都民のくらしむき 第6表（世帯人員別）の CSV から階層 × 項目の行を取り出す処理のテスト。"""

import csv

from pipelines.household_budget_by_size import _is_target
from pipelines.household_budget_by_income import _parse

_CSV = """"項目","階層","大分類","中分類","小分類","項目名","都平均／実数（円）","都平均／構成比（％）","2人／実数（円）","2人／構成比（％）","5人以上／実数（円）","5人以上／構成比（％）"
"0","0","0","0","0","世帯数分布",10000,-,379,-,"2,263",-
"2","2","0","0","0","生計支出",369924,-,283920,-,"200,000",-
"2","3","0","0","0","消費支出",351556,100.0,283920,100.0,"190,000",100.0
"2","4","1","0","0","食料",104143,29.6,80572,28.4,"60,000",31.5
"","","","","","","","","","","",""
"東京都生計分析調査　令和 7年","","","","","","","","","","",""
"第６表　世帯人員別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―","","","","","","","","","","",""
"""


def test_parse_puts_class_name_in_size_class():
    records = _parse(_CSV, 2025, class_field="size_class")
    assert len(records) == 4 * 3
    assert all("income_class" not in r for r in records)
    food = {r["size_class"]: r for r in records if r["item"] == "生計支出／消費支出／食料"}
    assert set(food) == {"都平均", "2人", "5人以上"}
    assert (food["2人"]["value"], food["2人"]["share"]) == ("80572", "28.4")
    assert food["5人以上"]["value"] == "60,000"
    # 第6表に対前年増加率の列は無いので空
    assert food["都平均"]["growth_rate"] == ""


def test_is_target_accepts_title_variants():
    for title in (
        "第６表　世帯人員別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
        "第６表　世帯人員別１世帯当たり年平均１か月間の用途別生計支出　―　全　世　帯　―",
        "第６表　世帯人員別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―",
    ):
        assert _is_target(list(csv.reader([f'"{title}","",""'])))
    for title in (
        "第６表　世帯人員別１世帯当たり年平均１か月間の収入と用途別生計支出　―勤労者世帯―",
        "第６表　年間収入階級別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
    ):
        assert not _is_target(list(csv.reader([f'"{title}","",""'])))
