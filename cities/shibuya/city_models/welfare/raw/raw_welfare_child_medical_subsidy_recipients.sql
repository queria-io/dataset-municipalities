{# 子ども医療費助成の受給者数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/welfare/child_medical_subsidy_recipients.ndjson',
    format='newline_delimited',
    columns={
        '学齢期': 'VARCHAR',
        '受給者数': 'BIGINT',
        '年度': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
