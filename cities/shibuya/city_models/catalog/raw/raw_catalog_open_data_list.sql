{# オープンデータ一覧の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/catalog/open_data_list.ndjson',
    format='newline_delimited',
    columns={
        'ファイル_ID': 'VARCHAR',
        '全国地方公共団体コード': 'VARCHAR',
        'データセット_タイトル': 'VARCHAR',
        'データセット_概要': 'VARCHAR',
        'データセット_キーワード': 'VARCHAR',
        'データセット_分類_渋谷カテゴリ': 'VARCHAR',
        'データセット_分類_自治体標準ODS': 'VARCHAR',
        'データセット_最終更新日': 'VARCHAR',
        'データセット_対象期間': 'VARCHAR',
        'データセット_最終更新日時': 'VARCHAR',
        'データセット_更新頻度': 'VARCHAR',
        'データセット_URL': 'VARCHAR',
        'ファイル_ダウンロードURL': 'VARCHAR',
        'ファイル_形式': 'VARCHAR',
        'ファイル_ライセンス': 'VARCHAR',
        'ファイル_API対応有無': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
