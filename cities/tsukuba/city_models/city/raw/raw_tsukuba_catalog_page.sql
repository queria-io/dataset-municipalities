{# 市の HP のオープンデータ一覧の行と、掲載ページの HTTP ステータス（pipelines/catalog.py が書く） #}
SELECT * FROM read_parquet('data/catalog/pages.parquet')
