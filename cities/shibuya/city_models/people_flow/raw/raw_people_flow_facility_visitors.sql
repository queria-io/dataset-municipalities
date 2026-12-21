{# 主な公共施設の入場者数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/people_flow/facility_visitors.ndjson',
    format='newline_delimited',
    columns={
        '施設コード': 'VARCHAR',
        '施設名称': 'VARCHAR',
        '日付': 'VARCHAR',
        '時刻_FROM': 'VARCHAR',
        '時刻_TO': 'VARCHAR',
        '入館数': 'BIGINT',
        '退館数': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
