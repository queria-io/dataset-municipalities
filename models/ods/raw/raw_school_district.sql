{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# 小中学校通学区域情報。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_school_district.parquet')
