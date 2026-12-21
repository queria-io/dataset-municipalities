{# ハチ公バスの利用者数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/community_bus_passengers_by_stop.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        '年': 'BIGINT',
        '年度_西暦': 'VARCHAR',
        '月': 'BIGINT',
        'コミュニティバス名': 'VARCHAR',
        'ルート': 'VARCHAR',
        '利用者数': 'BIGINT',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
