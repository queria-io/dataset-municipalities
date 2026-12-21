{# 国民健康保険 健診受診率の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/nhi_checkup_rates.ndjson',
    format='newline_delimited',
    columns={
        '年': 'VARCHAR',
        '受診率___': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
