{# 都民のくらしむき（第4表）の取得元（1行 = 1年報）。
   pipelines/household_budget_by_income_septile.py が
   data/household_budget_by_income_septile/source.ndjson に保存する。 #}

select *
from read_json(
    'data/household_budget_by_income_septile/source.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'url': 'VARCHAR',
        'fetched_at': 'VARCHAR',
        'row_count': 'VARCHAR'
    }
)
