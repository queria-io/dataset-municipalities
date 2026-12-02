{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 地域・年齢別人口。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_population.parquet')
