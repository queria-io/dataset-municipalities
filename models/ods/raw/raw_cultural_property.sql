{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 文化財一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_cultural_property.parquet')
