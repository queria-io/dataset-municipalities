{# 渋谷区の人口（10歳階級別）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/population/population_by_10_year_age.ndjson',
    format='newline_delimited',
    columns={
        'データ年月': 'VARCHAR',
        '全国地方公共団体コード': 'VARCHAR',
        '都道府県': 'VARCHAR',
        '市区町村': 'VARCHAR',
        '地域名': 'VARCHAR',
        '住民種別': 'VARCHAR',
        '年齢_10歳階級': 'VARCHAR',
        '人口_合計': 'BIGINT',
        '人口_男性': 'BIGINT',
        '人口_女性': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
