{# 渋谷区の人口（町丁目別）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/population/population_by_town.ndjson',
    format='newline_delimited',
    columns={
        'データ年月': 'VARCHAR',
        '全国地方公共団体コード': 'VARCHAR',
        '都道府県': 'VARCHAR',
        '市区町村': 'VARCHAR',
        '町丁目': 'VARCHAR',
        '町丁目コード': 'VARCHAR',
        '人口_合計': 'BIGINT',
        '人口_男性': 'BIGINT',
        '人口_女性': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
