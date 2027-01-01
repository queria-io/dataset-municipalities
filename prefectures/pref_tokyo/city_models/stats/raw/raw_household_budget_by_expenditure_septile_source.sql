{# 都民のくらしむき（生計支出7分位階層別。2012年からは第2表、2011年までは第3表）の取得元（1行 = 1年報）。
   pipelines/household_budget_by_expenditure_septile.py が
   data/household_budget_by_expenditure_septile/source.ndjson に保存する。 #}

select *
from read_json(
    'data/household_budget_by_expenditure_septile/source.ndjson',
    format='newline_delimited',
    columns={
        'report_year': 'VARCHAR',
        'url': 'VARCHAR',
        'fetched_at': 'VARCHAR',
        'row_count': 'VARCHAR'
    }
)
