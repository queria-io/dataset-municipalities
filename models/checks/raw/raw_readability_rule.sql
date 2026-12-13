{# scripts/build_city.py が書く機械判読性の採点の結果。取得したままの形 #}

select * from read_parquet('build/checks_readability_rule.parquet')
