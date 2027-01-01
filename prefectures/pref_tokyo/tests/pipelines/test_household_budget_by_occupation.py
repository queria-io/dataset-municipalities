"""都民のくらしむき 第9表（職能形態別）の CSV から階層 × 項目の行を取り出す処理のテスト。"""

import csv

from pipelines.household_budget_by_income import _parse
from pipelines.household_budget_by_occupation import _is_target

_CSV = """"項目","階層","大分類","中分類","小分類","項目名","都平均／実数（円）","都平均／構成比（％）","経営職／実数（円）","経営職／構成比（％）","（再掲）勤労者世帯のうち正規の職員・従業員／実数（円）","（再掲）勤労者世帯のうち正規の職員・従業員／構成比（％）"
"0","0","0","0","0","世帯数分布",10000,-,545,-,"4,706",-
"2","2","0","0","0","生計支出",369924,-,483920,-,"200,000",-
"2","3","0","0","0","消費支出",351556,100.0,451920,100.0,"190,000",100.0
"2","4","1","0","0","食料",104143,29.6,120572,26.7,"60,000",31.5
"","","","","","","","","","","",""
"東京都生計分析調査　令和 7年","","","","","","","","","","",""
"第９表　職能形態別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―","","","","","","","","","","",""
"""


def test_parse_puts_class_name_in_occupation_class():
    records = _parse(_CSV, 2025, class_field="occupation_class")
    assert len(records) == 4 * 3
    assert all("income_class" not in r for r in records)
    food = {
        r["occupation_class"]: r
        for r in records
        if r["item"] == "生計支出／消費支出／食料"
    }
    assert set(food) == {
        "都平均",
        "経営職",
        "（再掲）勤労者世帯のうち正規の職員・従業員",
    }
    assert (food["経営職"]["value"], food["経営職"]["share"]) == ("120572", "26.7")
    assert food["（再掲）勤労者世帯のうち正規の職員・従業員"]["value"] == "60,000"
    # 第9表に対前年増加率の列は無いので空
    assert food["都平均"]["growth_rate"] == ""


def test_is_target_accepts_title_variants():
    for title in (
        "第９表　職能形態別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
        "第９表　職能形態別１世帯当たり年平均１か月間の用途別生計支出　―　全　世　帯　―",
        "第９表　職能形態別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―",
    ):
        assert _is_target(list(csv.reader([f'"{title}","",""'])))
    for title in (
        "第９表　職能形態別１世帯当たり年平均１か月間の収入と用途別生計支出　―勤労者世帯―",
        "第９表　年間収入階級別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
    ):
        assert not _is_target(list(csv.reader([f'"{title}","",""'])))
