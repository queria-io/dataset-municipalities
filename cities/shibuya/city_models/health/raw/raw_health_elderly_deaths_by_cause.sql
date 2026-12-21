{# 後期高齢者医療保険 主な死因別にみた死亡数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/elderly_deaths_by_cause.ndjson',
    format='newline_delimited',
    columns={
        '年': 'VARCHAR',
        '対象': 'VARCHAR',
        '死亡数': 'VARCHAR',
        '死因': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
