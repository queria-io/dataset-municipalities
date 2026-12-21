{# 渋谷区の世帯数（町丁目・住民種別・四半期ごと）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/population/households_by_town_quarterly.ndjson',
    format='newline_delimited',
    columns={
        'データ年月': 'VARCHAR',
        '全国地方公共団体コード': 'VARCHAR',
        '都道府県': 'VARCHAR',
        '市区町村': 'VARCHAR',
        '町丁目': 'VARCHAR',
        '町丁目コード': 'VARCHAR',
        '世帯数_合計': 'BIGINT',
        '世帯数_外国': 'BIGINT',
        '世帯数_日本': 'BIGINT',
        '世帯数_複国': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
