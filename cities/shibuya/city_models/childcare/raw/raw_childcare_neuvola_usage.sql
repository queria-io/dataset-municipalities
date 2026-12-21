{# ネウボラ利用状況の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/childcare/neuvola_usage.ndjson',
    format='newline_delimited',
    columns={
        '区分': 'VARCHAR',
        '分類': 'VARCHAR',
        '年度': 'VARCHAR',
        '月': 'VARCHAR',
        '人数または回数': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
