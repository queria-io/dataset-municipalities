{# クーリングシェルターの生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/disaster_prevention/cooling_shelters.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        'ID': 'BIGINT',
        '施設名称': 'VARCHAR',
        '名称_カナ': 'VARCHAR',
        '所在地_連結表記': 'VARCHAR',
        '所在地_都道府県': 'VARCHAR',
        '所在地_市区町村': 'VARCHAR',
        '所在地_町字': 'VARCHAR',
        '所在地_番地以下': 'VARCHAR',
        '建物名等_方書_': 'VARCHAR',
        '緯度': 'DOUBLE',
        '経度': 'DOUBLE',
        '利用可能時間': 'VARCHAR',
        '利用場所': 'VARCHAR',
        '受入可能人数': 'BIGINT',
        '受入可能人数_備考': 'VARCHAR',
        'URL_施設1': 'VARCHAR',
        'URL_施設2': 'VARCHAR',
        '所管': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
