{# 放置自転車集積場と駐輪場の対応表の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/abandoned_bicycle_storage_parking.ndjson',
    format='newline_delimited',
    columns={
        '施設名_データ': 'VARCHAR',
        '施設名': 'VARCHAR',
        '運営会社': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
