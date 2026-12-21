{# 店舗販売業の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/drug_stores.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        '地方公共団体名': 'VARCHAR',
        'No': 'BIGINT',
        '業態': 'VARCHAR',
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
        '開設者名称_情報公開用_': 'VARCHAR',
        '業態状態': 'VARCHAR',
        '許可開始日': 'VARCHAR',
        '許可番号': 'VARCHAR',
        '初回許可日': 'VARCHAR',
        '業態廃止日': 'VARCHAR',
        '業態休止日': 'VARCHAR',
        '医薬品区分': 'VARCHAR',
        '管理者氏名': 'VARCHAR',
        '管理者の資格要件': 'VARCHAR',
        '薬剤師数': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
