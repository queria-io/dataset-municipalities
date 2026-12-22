{# 主な施設利用概況（人数カウンター、月ごとの公開分）の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/people_flow/facility_people_counter_monthly.ndjson',
    format='newline_delimited',
    columns={
        '日時': 'VARCHAR',
        '日付': 'VARCHAR',
        '時刻': 'VARCHAR',
        '時刻2': 'VARCHAR',
        '施設名称': 'VARCHAR',
        '入館数': 'BIGINT',
        '退館数': 'BIGINT',
        '滞留数': 'BIGINT',
        '平均滞留人数': 'DOUBLE',
        '平均滞留時間': 'DOUBLE',
        '最大滞留人数': 'VARCHAR',
        '最大滞留時刻': 'VARCHAR',
        '施設コード': 'VARCHAR',
        'ObjectId': 'VARCHAR',
        '入館': 'BIGINT',
        '退館': 'BIGINT',
        '滞留': 'BIGINT',
        'ObjectId2': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
