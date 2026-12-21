{# 公衆無線LANアクセスポイント一覧の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/facilities/public_wifi.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        'No': 'BIGINT',
        '名称': 'VARCHAR',
        '名称_カナ': 'VARCHAR',
        '名称_英字': 'VARCHAR',
        '所在地_全国地方公共団体コード': 'VARCHAR',
        '所在地_連結表記': 'VARCHAR',
        '所在地_都道府県': 'VARCHAR',
        '所在地_市区町村': 'VARCHAR',
        '所在地_町字': 'VARCHAR',
        '所在地_番地以下': 'VARCHAR',
        '建物名等_方書_': 'VARCHAR',
        '所在地_スポット': 'VARCHAR',
        '緯度': 'DOUBLE',
        '経度': 'DOUBLE',
        '設置事業者': 'VARCHAR',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
