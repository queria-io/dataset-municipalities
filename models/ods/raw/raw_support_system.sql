{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 支援制度（給付金）情報。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_support_system.parquet')
