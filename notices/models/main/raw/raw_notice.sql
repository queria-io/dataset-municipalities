{# scripts/build_notices.py が巡回して書いた行 #}

select * from read_parquet('build/notice.parquet')
