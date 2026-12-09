{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 公衆無線LANアクセスポイント一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_public_wireless_lan.parquet')
