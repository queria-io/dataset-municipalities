{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# ゴミの分別方法一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_garbage_separation.parquet')
