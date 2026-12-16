{# 掲載ページとファイルの組（pipelines/catalog.py が書く） #}
SELECT * FROM read_parquet('data/catalog/files.parquet')
