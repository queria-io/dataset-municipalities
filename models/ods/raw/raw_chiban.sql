{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 地番参考図。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_chiban.parquet')
