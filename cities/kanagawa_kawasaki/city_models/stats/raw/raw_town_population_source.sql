{# 町丁別の世帯数・人口と年齢別人口の取得元（1行 = 1つの Excel）。
   pipelines/town_population.py が data/town_population/source.ndjson に保存する。 #}

select *
from read_json(
    'data/town_population/source.ndjson',
    format='newline_delimited',
    columns={
        'kind': 'VARCHAR',
        'as_of_date': 'VARCHAR',
        'page': 'VARCHAR',
        'url': 'VARCHAR',
        'fetched_at': 'VARCHAR',
        'status': 'VARCHAR',
        'row_count': 'VARCHAR'
    }
)
