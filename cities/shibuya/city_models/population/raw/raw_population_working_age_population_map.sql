{# 国勢調査 生産年齢人口（町丁目の地図）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/population/working_age_population_map.ndjson',
    format='newline_delimited',
    columns={
        'FID': 'BIGINT',
        'S_NAME': 'VARCHAR',
        'pop14minus': 'BIGINT',
        'pop15to64': 'BIGINT',
        'pop65plus': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
