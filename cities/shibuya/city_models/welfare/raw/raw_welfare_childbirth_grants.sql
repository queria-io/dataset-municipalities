{# ハッピーマザー出産助成金支給件数・支給額の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/welfare/childbirth_grants.ndjson',
    format='newline_delimited',
    columns={
        '年度': 'VARCHAR',
        '月': 'VARCHAR',
        '区分': 'VARCHAR',
        '支給件数': 'BIGINT',
        '支給金額': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
