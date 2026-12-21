{# ひとり親家庭等手当の受給者数の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/welfare/single_parent_allowance_recipients.ndjson',
    format='newline_delimited',
    columns={
        '種別': 'VARCHAR',
        '受給者数': 'BIGINT',
        '年度': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
