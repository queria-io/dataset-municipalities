{# 東京都生計分析調査「都民のくらしむき」年報の生計支出7分位階層別の用途別生計支出（全世帯。2012年からは第2表、2011年までは第3表）。
   pipelines/household_budget_by_expenditure_septile.py が各年報の表を階層 × 項目の行に分けて
   data/household_budget_by_expenditure_septile/household_budget_by_expenditure_septile.ndjson に保存する。
   取得元 URL は raw_household_budget_by_expenditure_septile_source を参照。 #}

select *
from read_json(
    'data/household_budget_by_expenditure_septile/household_budget_by_expenditure_septile.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'expenditure_septile': 'VARCHAR',
        'item': 'VARCHAR',
        'unit': 'VARCHAR',
        'value': 'VARCHAR',
        'share': 'VARCHAR',
        'growth_rate': 'VARCHAR'
    }
)
