{# 自転車走行空間マップの生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/bicycle_lanes.ndjson',
    format='newline_delimited',
    columns={
        'FID': 'BIGINT',
        '住所': 'VARCHAR',
        '整備年': 'VARCHAR',
        '整備形': 'VARCHAR',
        '延長': 'VARCHAR',
        'Shape_Leng': 'DOUBLE',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
