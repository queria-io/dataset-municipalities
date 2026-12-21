{# 国民健康保険 特定健康診査の受診状況の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/nhi_specific_checkup_status.ndjson',
    format='newline_delimited',
    columns={
        '年度': 'BIGINT',
        'レコード種別': 'VARCHAR',
        '性別': 'VARCHAR',
        '年齢': 'BIGINT',
        '健診受診者数': 'BIGINT',
        '健診対象者': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
