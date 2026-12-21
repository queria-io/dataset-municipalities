{# 国民健康保険 被保険者数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/nhi_insured_persons.ndjson',
    format='newline_delimited',
    columns={
        '年': 'VARCHAR',
        '被保険者数': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
