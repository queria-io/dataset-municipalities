{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 消防水利施設一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_fire_hydrant.parquet')
