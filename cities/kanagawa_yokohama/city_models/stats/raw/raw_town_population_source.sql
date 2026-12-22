{# 町丁別の世帯数と人口、年齢別人口の取得元（1行=1時点。kind は population / age）。
   pipelines/town_population.py が data/town_population/source.ndjson に保存する。 #}

select *
from read_json(
    'data/town_population/source.ndjson',
    format='newline_delimited',
    columns={
        'kind': 'VARCHAR',
        'as_of_date': 'VARCHAR',
        'url': 'VARCHAR',
        'fetched_at': 'VARCHAR',
        'status': 'VARCHAR',
        'row_count': 'VARCHAR'
    }
)
