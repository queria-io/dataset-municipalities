{# AED設置場所一覧の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/disaster_prevention/aeds.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        'No': 'BIGINT',
        '名称': 'VARCHAR',
        '名称_カナ': 'VARCHAR',
        '名称_英字': 'VARCHAR',
        '所在地_全国地方公共団体コード': 'VARCHAR',
        '所在地_連結表記': 'VARCHAR',
        '所在地_都道府県名': 'VARCHAR',
        '所在地_市区町村名': 'VARCHAR',
        '所在地_町字': 'VARCHAR',
        '所在地_番地以下': 'VARCHAR',
        '方書': 'VARCHAR',
        '緯度': 'DOUBLE',
        '経度': 'DOUBLE',
        '設置位置': 'VARCHAR',
        '電話番号': 'VARCHAR',
        '法人番号': 'VARCHAR',
        '利用可能曜日': 'VARCHAR',
        '開始時間': 'VARCHAR',
        '終了時間': 'VARCHAR',
        '利用可能日時特記事項': 'VARCHAR',
        'URL': 'VARCHAR',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
