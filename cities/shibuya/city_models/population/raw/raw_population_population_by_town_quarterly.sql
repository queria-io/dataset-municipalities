{# 渋谷区の人口（町丁目・住民種別・年齢幅・性別・四半期ごと）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/population/population_by_town_quarterly.ndjson',
    format='newline_delimited',
    columns={
        'データ年月': 'VARCHAR',
        '全国地方公共団体コード': 'VARCHAR',
        '都道府県': 'VARCHAR',
        '市区町村': 'VARCHAR',
        '町丁目': 'VARCHAR',
        '町丁目コード': 'VARCHAR',
        '住民種別': 'VARCHAR',
        '年齢幅': 'VARCHAR',
        '人口_合計': 'BIGINT',
        '人口_女性': 'BIGINT',
        '人口_男性': 'BIGINT',
        '人口_その他の性別': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
