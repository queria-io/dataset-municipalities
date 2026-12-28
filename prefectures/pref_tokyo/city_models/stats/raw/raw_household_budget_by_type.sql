{# 東京都生計分析調査「都民のくらしむき」年報の第7表（世帯類型別の用途別生計支出、全世帯）。
   pipelines/household_budget_by_type.py が各年報の表を世帯類型 × 項目の行に分けて
   data/household_budget_by_type/household_budget_by_type.ndjson に保存する。
   取得元 URL は raw_household_budget_by_type_source を参照。 #}

select *
from read_json(
    'data/household_budget_by_type/household_budget_by_type.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'household_type': 'VARCHAR',
        'item': 'VARCHAR',
        'unit': 'VARCHAR',
        'value': 'VARCHAR',
        'share': 'VARCHAR'
    }
)
