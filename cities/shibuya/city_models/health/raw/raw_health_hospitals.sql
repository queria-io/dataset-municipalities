{# 病院一覧の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/hospitals.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        '地方公共団体名': 'VARCHAR',
        'No': 'VARCHAR',
        '施設分類': 'VARCHAR',
        '施設状態': 'VARCHAR',
        '施設名称': 'VARCHAR',
        '施設郵便番号': 'VARCHAR',
        '施設所在地_連結表記': 'VARCHAR',
        '施設所在地_都道府県': 'VARCHAR',
        '施設所在地_市区町村': 'VARCHAR',
        '施設所在地_町字': 'VARCHAR',
        '施設番地': 'VARCHAR',
        '施設枝番': 'VARCHAR',
        '緯度': 'DOUBLE',
        '経度': 'DOUBLE',
        '施設電話番号': 'VARCHAR',
        '開設者名称': 'VARCHAR',
        '開設者住所': 'VARCHAR',
        '診療科目名称': 'VARCHAR',
        '一般病床数': 'BIGINT',
        '療養病床数': 'BIGINT',
        '精神病床数': 'BIGINT',
        '結核病床数': 'BIGINT',
        '病床総数': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
