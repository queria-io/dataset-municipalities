{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 食品等営業許可・届出一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_food_business.parquet')
