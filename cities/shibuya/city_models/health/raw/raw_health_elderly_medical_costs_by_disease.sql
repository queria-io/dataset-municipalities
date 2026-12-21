{# 後期高齢者医療保険 疾病別医療費の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/elderly_medical_costs_by_disease.ndjson',
    format='newline_delimited',
    columns={
        '年': 'VARCHAR',
        '対象': 'VARCHAR',
        '最大医療資源傷病名': 'VARCHAR',
        '被保険者一人あたりの医療費_円_': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
