{# 国民健康保険 ウェルネス推進の指標の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/health/nhi_wellness_indicators.ndjson',
    format='newline_delimited',
    columns={
        '年度': 'BIGINT',
        'レコード種別': 'VARCHAR',
        '集計単位': 'VARCHAR',
        '属性': 'VARCHAR',
        '値': 'DOUBLE',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
