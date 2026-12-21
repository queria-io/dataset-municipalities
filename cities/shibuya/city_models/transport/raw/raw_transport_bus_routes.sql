{# 渋谷周辺バス路線の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/bus_routes.ndjson',
    format='newline_delimited',
    columns={
        'N07_002': 'VARCHAR',
        'N07_003': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
