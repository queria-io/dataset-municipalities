{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 投票所一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_polling_place.parquet')
