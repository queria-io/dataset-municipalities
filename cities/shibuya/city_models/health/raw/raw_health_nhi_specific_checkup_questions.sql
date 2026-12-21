{# 国民健康保険 特定健康診査の設問の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/nhi_specific_checkup_questions.ndjson',
    format='newline_delimited',
    columns={
        '設問': 'VARCHAR',
        '質問票項目': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
