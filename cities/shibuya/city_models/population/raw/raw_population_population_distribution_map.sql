{# 人口分布（町丁目の地図）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/population/population_distribution_map.ndjson',
    format='newline_delimited',
    columns={
        '町丁目': 'VARCHAR',
        '人口_0_14歳_': 'BIGINT',
        '人口_15_64歳_': 'BIGINT',
        '人口_65歳以上_': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
