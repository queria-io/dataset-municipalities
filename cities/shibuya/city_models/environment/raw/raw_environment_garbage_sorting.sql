{# ごみの分別方法一覧の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/environment/garbage_sorting.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        'No': 'BIGINT',
        '品目_頭文字': 'VARCHAR',
        '品目': 'VARCHAR',
        '分別区分': 'VARCHAR',
        '注意点': 'VARCHAR',
        '料金種別': 'VARCHAR',
        '料金': 'VARCHAR',
        '料金備考': 'VARCHAR',
        '備考': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
