{# 渋谷区安全安心パトロールの指導実績の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/public_safety/patrol_guidance.ndjson',
    format='newline_delimited',
    columns={
        '区分': 'VARCHAR',
        '管轄': 'VARCHAR',
        '日付': 'VARCHAR',
        '時間帯': 'VARCHAR',
        '曜日': 'VARCHAR',
        '都道府県': 'VARCHAR',
        '市区町村': 'VARCHAR',
        '住所': 'VARCHAR',
        '種別': 'VARCHAR',
        '通報': 'VARCHAR',
        '備考': 'VARCHAR',
        '人数又は台数': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
