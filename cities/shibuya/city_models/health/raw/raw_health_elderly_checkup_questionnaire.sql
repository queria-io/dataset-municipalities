{# 後期高齢者医療保険 健診質問票回答結果の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/elderly_checkup_questionnaire.ndjson',
    format='newline_delimited',
    columns={
        '設問文': 'VARCHAR',
        '年': 'VARCHAR',
        '選択肢': 'VARCHAR',
        '回答数': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
