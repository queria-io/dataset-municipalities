{# 渋谷南部の歩行路と勾配の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/transport/south_shibuya_walkway_slopes.ndjson',
    format='newline_delimited',
    columns={
        'FID': 'BIGINT',
        'link_id': 'VARCHAR',
        'start_id': 'VARCHAR',
        'end_id': 'VARCHAR',
        'rt_struct': 'BIGINT',
        'route_type': 'BIGINT',
        'direction': 'BIGINT',
        'width': 'BIGINT',
        'vtcl_slope': 'BIGINT',
        'lev_diff': 'BIGINT',
        'tfc_signal': 'BIGINT',
        'tfc_s_type': 'BIGINT',
        'brail_tile': 'BIGINT',
        'elevator': 'BIGINT',
        'roof': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_geometry': 'VARCHAR',
        '_arcgis_item': 'VARCHAR'
    }
)
