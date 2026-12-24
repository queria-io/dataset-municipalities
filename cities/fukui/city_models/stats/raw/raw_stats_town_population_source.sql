{# 町丁別の世帯数・人口と年齢別人口の取得元（1行 = 1つのファイルの 1 つの時点）。
   年齢別人口の行の difference_ の列は、同じ日付の町丁別の人口との差（年齢別 - 町丁別）で、差のある町丁の数と、差の計・男・女の和。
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
        'row_count': 'VARCHAR',
        'difference_towns': 'VARCHAR',
        'difference_total': 'VARCHAR',
        'difference_male': 'VARCHAR',
        'difference_female': 'VARCHAR'
    }
)
