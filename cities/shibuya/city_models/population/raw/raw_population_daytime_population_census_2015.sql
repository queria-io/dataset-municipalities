{# 平成27年国勢調査 昼間人口・夜間人口（町丁目の地図）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/population/daytime_population_census_2015.ndjson',
    format='newline_delimited',
    columns={
        '町丁目': 'VARCHAR',
        '昼間人口': 'BIGINT',
        '夜間人口': 'BIGINT',
        '昼夜間人口比': 'DOUBLE',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
