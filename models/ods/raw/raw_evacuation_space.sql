{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 指定緊急避難場所一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_evacuation_space.parquet')
