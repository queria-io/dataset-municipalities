{# ハチ公バス路線の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/community_bus_routes.ndjson',
    format='newline_delimited',
    columns={
        'route_id': 'BIGINT',
        'route_name': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
