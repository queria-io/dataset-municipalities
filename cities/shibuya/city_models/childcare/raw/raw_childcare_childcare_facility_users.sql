{# 子育て関連施設の利用状況の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/childcare/childcare_facility_users.ndjson',
    format='newline_delimited',
    columns={
        '年度': 'VARCHAR',
        '施設名': 'VARCHAR',
        '区分': 'VARCHAR',
        '対象': 'VARCHAR',
        '月': 'VARCHAR',
        '利用者数': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
