{# 町丁目別の世帯数・人口と年齢別人口の取得元（1行 = 1つのファイル）。
   pipelines/town_population.py が data/town_population/source.ndjson に保存する。
   原典の誤りで使わなかった時点のファイルは status が skipped で、reason に理由を持つ。 #}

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
        'row_count': 'VARCHAR',
        'reason': 'VARCHAR'
    }
)
