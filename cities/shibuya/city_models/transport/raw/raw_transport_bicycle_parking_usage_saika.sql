{# 駐輪場の入出庫台数記録（サイカパーキング運営の駐輪場）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/bicycle_parking_usage_saika.ndjson',
    format='newline_delimited',
    columns={
        '年度': 'BIGINT',
        'データ年月': 'BIGINT',
        '駐車場名称': 'VARCHAR',
        '車両区分': 'VARCHAR',
        '値区分': 'VARCHAR',
        '値': 'BIGINT',
        '運営会社': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
