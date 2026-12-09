{# 都民のくらしむき（第3表）の取得元（1行 = 1年報）。
   pipelines/household_budget_by_income.py が
   data/household_budget_by_income/source.ndjson に保存する。 #}

{{ config(materialized='table') }}

select *
from read_json(
    'data/household_budget_by_income/source.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'url': 'VARCHAR',
        'fetched_at': 'VARCHAR',
        'row_count': 'VARCHAR'
    }
)
