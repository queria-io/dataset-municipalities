{# 国民健康保険 特定健康診査の回答集計の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/nhi_specific_checkup_answers.ndjson',
    format='newline_delimited',
    columns={
        '年度': 'BIGINT',
        '集計単位': 'VARCHAR',
        '分類': 'VARCHAR',
        '設問': 'VARCHAR',
        '項目': 'VARCHAR',
        '回答者数_総計': 'BIGINT',
        '該当率____総計': 'DOUBLE',
        '回答者数_男性': 'BIGINT',
        '該当率____男性': 'VARCHAR',
        '回答者数_女性': 'BIGINT',
        '該当率____女性': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
