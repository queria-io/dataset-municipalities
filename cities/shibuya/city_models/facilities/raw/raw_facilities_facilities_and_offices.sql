{# 渋谷区の施設・事業所の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/facilities/facilities_and_offices.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        '地方公共団体名': 'VARCHAR',
        '事業所名': 'VARCHAR',
        '住所': 'VARCHAR',
        '経度': 'DOUBLE',
        '緯度': 'DOUBLE',
        '電話番号': 'VARCHAR',
        '利用可能時間特記事項': 'VARCHAR',
        'サービスの種類': 'VARCHAR',
        '地区名': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
