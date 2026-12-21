{# ダイオキシン類濃度の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/environment/dioxin_levels.ndjson',
    format='newline_delimited',
    columns={
        '測定カテゴリ分類': 'VARCHAR',
        '単位': 'VARCHAR',
        '測定地点': 'VARCHAR',
        '年度': 'VARCHAR',
        '測定値': 'DOUBLE',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
