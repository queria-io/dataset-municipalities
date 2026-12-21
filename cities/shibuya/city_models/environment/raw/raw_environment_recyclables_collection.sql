{# 資源回収量の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/environment/recyclables_collection.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        '年': 'BIGINT',
        '月': 'BIGINT',
        '年度_西暦': 'BIGINT',
        '資源種類': 'VARCHAR',
        '資源回収量_kg': 'BIGINT',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
