"""都民のくらしむき 第7表（世帯類型別）の CSV から世帯類型 × 項目の行を取り出す処理のテスト。"""

import csv

from pipelines.household_budget_by_income import _parse
from pipelines.household_budget_by_type import _is_target

_CSV = """"項目","階層","大分類","中分類","小分類","項目名","都平均／実数（円）","都平均／構成比（％）","夫婦のみの世帯／実数（円）","夫婦のみの世帯／構成比（％）","一人親と未婚の子供から成る世帯／母親と20歳未満の子供のみの世帯／実数（円）","一人親と未婚の子供から成る世帯／母親と20歳未満の子供のみの世帯／構成比（％）"
"0","0","0","0","0","世帯数分布",10000,-,3933,-,94,-
"2","2","0","0","0","生計支出",369924,-,283920,-,"200,000",-
"2","3","0","0","0","消費支出",351556,100.0,283920,100.0,"190,000",100.0
"2","4","1","0","0","食料",104143,29.6,80572,28.4,"60,000",31.5
"","","","","","","","","","","",""
"東京都生計分析調査　令和 7年","","","","","","","","","","",""
"第７表　世帯類型別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―","","","","","","","","","","",""
"""

_SINGLE_PARENT = "一人親と未婚の子供から成る世帯／母親と20歳未満の子供のみの世帯"


def test_parse_puts_class_name_in_household_type():
    records = _parse(_CSV, 2025, class_field="household_type")
    assert len(records) == 4 * 3
    assert all("income_class" not in r for r in records)
    food = {
        r["household_type"]: r for r in records if r["item"] == "生計支出／消費支出／食料"
    }
    # 世帯類型の名前に「／」を含む内訳の列も、実数・構成比の見出しと取り違えない
    assert set(food) == {"都平均", "夫婦のみの世帯", _SINGLE_PARENT}
    assert (food["夫婦のみの世帯"]["value"], food["夫婦のみの世帯"]["share"]) == (
        "80572",
        "28.4",
    )
    assert food[_SINGLE_PARENT]["value"] == "60,000"
    # 第7表に対前年増加率の列は無いので空
    assert food["都平均"]["growth_rate"] == ""


def test_is_target_accepts_title_variants():
    for title in (
        "第７表　世帯形態別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
        "第７表　世帯類型別１世帯当たり年平均１か月間の用途別生計支出　―　全　世　帯　―",
        "第７表　世帯類型別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―",
    ):
        assert _is_target(list(csv.reader([f'"{title}","",""'])))
    for title in (
        "第７表　世帯類型別１世帯当たり年平均１か月間の収入と用途別生計支出　―勤労者世帯―",
        "第６表　世帯人員別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
    ):
        assert not _is_target(list(csv.reader([f'"{title}","",""'])))
