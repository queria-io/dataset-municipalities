{# Location Analyzer による通行人口（性別）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/people_flow/passing_population_by_sex.ndjson',
    format='newline_delimited',
    columns={
        '名称': 'VARCHAR',
        '種別': 'VARCHAR',
        '年': 'VARCHAR',
        '月': 'VARCHAR',
        '時間帯': 'VARCHAR',
        '性別': 'VARCHAR',
        '人数_の合計': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
