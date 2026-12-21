{# 在宅医療相談窓口相談件数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/home_care_consultations.ndjson',
    format='newline_delimited',
    columns={
        '年': 'VARCHAR',
        '総相談件数': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
