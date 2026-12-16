{# 市の HP から取得したファイルの記録（pipelines/source_file.py が書く）。paths は、取得したファイルと
   そこから作った CSV の手元のパス。各表の source_sha256 はこの paths で引く #}
SELECT * FROM read_parquet('data/source_file.parquet')
