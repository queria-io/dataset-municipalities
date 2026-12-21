{# 渋谷区安全安心パトロールの広報実績の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/public_safety/patrol_publicity.ndjson',
    format='newline_delimited',
    columns={
        '区分': 'VARCHAR',
        '管轄': 'VARCHAR',
        '日付': 'VARCHAR',
        '曜日': 'VARCHAR',
        '地区': 'VARCHAR',
        '郵便番号': 'VARCHAR',
        '種別': 'VARCHAR',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
