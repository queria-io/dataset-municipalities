{# 子育てに関する相談先（母親の就業状況別）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/childcare/parenting_consultation_by_mother_employment.ndjson',
    format='newline_delimited',
    columns={
        '区分': 'VARCHAR',
        '属性': 'VARCHAR',
        '回答者数あるいは回答割合___': 'DOUBLE',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
