{# 町名、条丁目別年齢（5歳階級）別人口の取得元（1行=1時点）。
   pipelines/town_population_by_age.py が data/town_population_by_age/source.ndjson に保存する。 #}

select *
from read_json(
    'data/town_population_by_age/source.ndjson',
    format='newline_delimited',
    columns={
        'as_of_date': 'VARCHAR',
        'url': 'VARCHAR',
        'fetched_at': 'VARCHAR',
        'status': 'VARCHAR',
        'row_count': 'VARCHAR'
    }
)
