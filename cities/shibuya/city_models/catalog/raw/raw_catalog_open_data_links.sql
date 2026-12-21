{# オープンデータ関連リンク集の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/catalog/open_data_links.ndjson',
    format='newline_delimited',
    columns={
        'No_': 'BIGINT',
        'タグ': 'VARCHAR',
        'データセットタイトル': 'VARCHAR',
        '概要': 'VARCHAR',
        '公開元': 'VARCHAR',
        'URL': 'VARCHAR',
        '備考': 'VARCHAR',
        'FID': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
