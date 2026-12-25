{# scripts/build_notices.py が書いた、見に行くページの一覧 #}

select * from read_parquet('build/source.parquet')
