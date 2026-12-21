{# ポイ捨て過料処分の実績の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/environment/littering_penalties.ndjson',
    format='newline_delimited',
    columns={
        '年': 'BIGINT',
        '月': 'BIGINT',
        '日': 'BIGINT',
        '曜日': 'VARCHAR',
        'エリア': 'VARCHAR',
        '年代': 'VARCHAR',
        '国籍': 'VARCHAR',
        '時間帯': 'VARCHAR',
        'ごみ種類': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
