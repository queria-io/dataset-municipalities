{# 高齢者理容・美容利用券サービスの対象店舗の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/welfare/elderly_barber_coupon_shops.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        'No': 'VARCHAR',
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
        '緯度': 'DOUBLE',
        '経度': 'DOUBLE',
        '電話番号': 'VARCHAR',
        '電話番号_オリジナル': 'VARCHAR',
        '分類': 'VARCHAR',
        '番号': 'VARCHAR',
        '車ｲｽ': 'VARCHAR',
        '出張': 'VARCHAR',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
