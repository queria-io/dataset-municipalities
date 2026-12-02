{# scripts/build_city.py が書く判定の結果。取得したままの形 #}

select * from read_parquet('build/checks_coverage.parquet')
