{# 避難場所エリアの生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/disaster_prevention/evacuation_areas.ndjson',
    format='newline_delimited',
    columns={
        'FID': 'BIGINT',
        '避難場所番': 'BIGINT',
        '避難場所名': 'VARCHAR',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
