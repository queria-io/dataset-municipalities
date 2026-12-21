{# がん検診受診率の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/cancer_screening_rates.ndjson',
    format='newline_delimited',
    columns={
        '年': 'VARCHAR',
        '受診率___': 'VARCHAR',
        '種類': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
