{# 渋谷区内の出張・車いす対応の理美容室の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/welfare/visiting_barber_shops.ndjson',
    format='newline_delimited',
    columns={
        '分類': 'VARCHAR',
        '番号': 'VARCHAR',
        '車ｲｽ': 'VARCHAR',
        '出張': 'VARCHAR',
        '店名': 'VARCHAR',
        '地区': 'VARCHAR',
        '町丁目': 'VARCHAR',
        '住所_マップ': 'VARCHAR',
        '住所': 'VARCHAR',
        '緯度': 'DOUBLE',
        '経度': 'DOUBLE',
        '電話': 'VARCHAR',
        '電話_Original_': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
