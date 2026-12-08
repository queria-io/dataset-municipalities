{# scripts/build_city.py が municipal_notices から取り出したこの市区町村の行 #}

select * from read_parquet('build/notices_notice.parquet')
