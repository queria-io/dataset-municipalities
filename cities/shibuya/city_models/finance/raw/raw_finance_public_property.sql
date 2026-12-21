{# 公有財産現在高の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/finance/public_property.ndjson',
    format='newline_delimited',
    columns={
        'データ日': 'BIGINT',
        '区分': 'VARCHAR',
        '価格_円_': 'VARCHAR',
        '数量': 'VARCHAR',
        '単位': 'VARCHAR',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
