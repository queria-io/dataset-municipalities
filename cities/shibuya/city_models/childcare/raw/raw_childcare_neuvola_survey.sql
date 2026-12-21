{# ネウボラアンケートの生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/childcare/neuvola_survey.ndjson',
    format='newline_delimited',
    columns={
        '設問': 'VARCHAR',
        '回答': 'VARCHAR',
        '年齢層': 'VARCHAR',
        '選択率___': 'DOUBLE',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
