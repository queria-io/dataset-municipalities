{# 都民のくらしむき（第19表）の取得元（1行 = 1年報）。
   pipelines/household_budget_workers_by_age.py が
   data/household_budget_workers_by_age/source.ndjson に保存する。 #}

select *
from read_json(
    'data/household_budget_workers_by_age/source.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'url': 'VARCHAR',
        'retrieved_at': 'VARCHAR',
        'row_count': 'VARCHAR'
    }
)
