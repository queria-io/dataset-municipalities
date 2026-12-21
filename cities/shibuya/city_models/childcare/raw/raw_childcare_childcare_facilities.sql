{# 子育て関連施設一覧＆ひろばの生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/childcare/childcare_facilities.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        '分類': 'VARCHAR',
        '施設名': 'VARCHAR',
        '住所': 'VARCHAR',
        '住所_方書': 'VARCHAR',
        '電話番号': 'VARCHAR',
        'FAX': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
