{# 東京都生計分析調査「都民のくらしむき」年報の第8表（住居所有形態別の用途別生計支出、全世帯）。
   pipelines/household_budget_by_tenure.py が各年報の表を階層 × 項目の行に分けて
   data/household_budget_by_tenure/household_budget_by_tenure.ndjson に保存する。
   取得元 URL は raw_household_budget_by_tenure_source を参照。 #}

select *
from read_json(
    'data/household_budget_by_tenure/household_budget_by_tenure.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'tenure_class': 'VARCHAR',
        'item': 'VARCHAR',
        'unit': 'VARCHAR',
        'value': 'VARCHAR',
        'share': 'VARCHAR'
    }
)
