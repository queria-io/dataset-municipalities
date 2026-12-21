{# 平成30年度 区民意識調査 コード表の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/resident_survey/survey_2018_codes.ndjson',
    format='newline_delimited',
    columns={
        '質問ID_選択肢ID': 'VARCHAR',
        '質問ID': 'VARCHAR',
        '選択肢ID': 'VARCHAR',
        '質問内容_選択肢内容': 'VARCHAR',
        'FID': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
