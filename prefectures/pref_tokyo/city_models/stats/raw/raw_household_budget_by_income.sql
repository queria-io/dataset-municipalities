{# 東京都生計分析調査「都民のくらしむき」年報の第3表（年間収入階級別の用途別生計支出、全世帯）。
   pipelines/household_budget_by_income.py が各年報の表を階級 × 項目の行に分けて
   data/household_budget_by_income/household_budget_by_income.ndjson に保存する。
   取得元 URL は raw_household_budget_by_income_source を参照。 #}

{{ config(materialized='table') }}

select *
from read_json(
    'data/household_budget_by_income/household_budget_by_income.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'income_class': 'VARCHAR',
        'item': 'VARCHAR',
        'unit': 'VARCHAR',
        'value': 'VARCHAR',
        'share': 'VARCHAR',
        'growth_rate': 'VARCHAR'
    }
)
