{# scripts/build_city.py が書く、機械判読性のルールを満たさない箇所。取得したままの形 #}

select * from read_parquet('build/checks_readability_violation.parquet')
