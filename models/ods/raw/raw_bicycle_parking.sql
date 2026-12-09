{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 公営駐輪場一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_bicycle_parking.parquet')
