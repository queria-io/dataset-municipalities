{# 医療機関等の数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/medical_institution_counts.ndjson',
    format='newline_delimited',
    columns={
        '年': 'VARCHAR',
        '属性': 'VARCHAR',
        '対象': 'VARCHAR',
        '値': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
