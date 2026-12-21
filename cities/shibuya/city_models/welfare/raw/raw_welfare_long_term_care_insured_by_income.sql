{# 介護保険 納付方法別・所得段階別の被保険者数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/welfare/long_term_care_insured_by_income.ndjson',
    format='newline_delimited',
    columns={
        'データ分類': 'VARCHAR',
        'データ種別': 'VARCHAR',
        'データ区分': 'VARCHAR',
        '年度': 'BIGINT',
        '値': 'DOUBLE',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
