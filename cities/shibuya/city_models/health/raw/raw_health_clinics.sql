{# 診療所、歯科診療所一覧の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/clinics.ndjson',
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
        '施設所在地': 'VARCHAR',
        '施設方書': 'VARCHAR',
        '施設町': 'VARCHAR',
        '施設番地': 'VARCHAR',
        '施設枝番': 'VARCHAR',
        '施設小枝': 'VARCHAR',
        '緯度': 'DOUBLE',
        '経度': 'DOUBLE',
        '施設電話番号': 'VARCHAR',
        '開設者名称': 'VARCHAR',
        '管理者氏名': 'VARCHAR',
        '開設許可日': 'VARCHAR',
        '開設許可番号': 'VARCHAR',
        '開設届出日': 'VARCHAR',
        '開設届出番号': 'VARCHAR',
        '施設開設日': 'VARCHAR',
        '施設休止日': 'VARCHAR',
        '施設廃止日': 'VARCHAR',
        '診療科目名称': 'VARCHAR',
        '病床総数': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
