{# 消火器の設置場所一覧の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/disaster_prevention/fire_extinguishers.ndjson',
    format='newline_delimited',
    columns={
        'No': 'VARCHAR',
        '所在地_全国地方公共団体コード': 'VARCHAR',
        '所在地_連結表記': 'VARCHAR',
        '所在地_都道府県': 'VARCHAR',
        '所在地_市区町村': 'VARCHAR',
        '所在地_町字': 'VARCHAR',
        '所在地_番地以下': 'VARCHAR',
        '建物名等_方書_': 'VARCHAR',
        '緯度': 'DOUBLE',
        '経度': 'DOUBLE',
        '所在地_設置区分': 'VARCHAR',
        '所在地_管轄警察署': 'VARCHAR',
        '所在地_町会': 'VARCHAR',
        '所在地_記号': 'VARCHAR',
        '種別_粉末': 'VARCHAR',
        '種別_中性': 'VARCHAR',
        '種別_加圧': 'VARCHAR',
        '種別_蓄圧': 'VARCHAR',
        '製造年': 'VARCHAR',
        '設置年': 'VARCHAR',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
