{# 東京都生計分析調査「都民のくらしむき」年報の第9表（職能形態別の用途別生計支出、全世帯）。
   pipelines/household_budget_by_occupation.py が各年報の表を階層 × 項目の行に分けて
   data/household_budget_by_occupation/household_budget_by_occupation.ndjson に保存する。
   取得元 URL は raw_household_budget_by_occupation_source を参照。 #}

select *
from read_json(
    'data/household_budget_by_occupation/household_budget_by_occupation.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'occupation_class': 'VARCHAR',
        'item': 'VARCHAR',
        'unit': 'VARCHAR',
        'value': 'VARCHAR',
        'share': 'VARCHAR'
    }
)
