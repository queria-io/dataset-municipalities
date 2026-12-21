{# 渋谷周辺バス停の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/bus_stops.ndjson',
    format='newline_delimited',
    columns={
        'P11_001': 'VARCHAR',
        'P11_003_1': 'VARCHAR',
        'P11_004_1': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
