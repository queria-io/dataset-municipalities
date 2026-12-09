{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 教育機関一覧。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_educational_institution.parquet')
