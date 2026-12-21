{# ごみ収集量の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/environment/garbage_collection.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        '日付': 'VARCHAR',
        '年': 'BIGINT',
        '月': 'BIGINT',
        '日': 'BIGINT',
        '年度_西暦': 'BIGINT',
        'ごみ種類': 'VARCHAR',
        'ごみ収集量_ton': 'DOUBLE',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
