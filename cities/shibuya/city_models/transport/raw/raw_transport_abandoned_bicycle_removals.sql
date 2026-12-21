{# 放置自転車の撤去活動実績の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/abandoned_bicycle_removals.ndjson',
    format='newline_delimited',
    columns={
        '年度': 'BIGINT',
        'データ月': 'VARCHAR',
        '集積所名': 'VARCHAR',
        '車両区分': 'VARCHAR',
        '値区分': 'VARCHAR',
        '値': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
