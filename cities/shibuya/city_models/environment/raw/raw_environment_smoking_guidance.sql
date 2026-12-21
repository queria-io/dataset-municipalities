{# 分煙対策 指導と過料処分の活動実績の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/environment/smoking_guidance.ndjson',
    format='newline_delimited',
    columns={
        '年度': 'BIGINT',
        '月': 'BIGINT',
        '日': 'BIGINT',
        '指導員_啓発員': 'VARCHAR',
        'データ種別': 'VARCHAR',
        '値区分': 'VARCHAR',
        '値': 'BIGINT',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
