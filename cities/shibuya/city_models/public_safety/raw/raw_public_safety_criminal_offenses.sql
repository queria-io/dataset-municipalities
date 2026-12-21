{# 渋谷区で発生した刑法犯数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/public_safety/criminal_offenses.ndjson',
    format='newline_delimited',
    columns={
        'データ年': 'BIGINT',
        '市区町村': 'VARCHAR',
        '町丁目': 'VARCHAR',
        '刑法犯種別': 'VARCHAR',
        '手口': 'VARCHAR',
        '刑法犯数': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
