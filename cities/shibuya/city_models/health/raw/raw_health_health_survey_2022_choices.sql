{# 令和4年度 渋谷区健康づくり区民意識調査 回答選択肢一覧の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/health_survey_2022_choices.ndjson',
    format='newline_delimited',
    columns={
        '設問': 'VARCHAR',
        '回答': 'VARCHAR',
        '回答番号': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
