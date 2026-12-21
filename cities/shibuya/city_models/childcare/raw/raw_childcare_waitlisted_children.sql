{# 待機児童数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/childcare/waitlisted_children.ndjson',
    format='newline_delimited',
    columns={
        '年月': 'VARCHAR',
        '属性': 'VARCHAR',
        '値': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
