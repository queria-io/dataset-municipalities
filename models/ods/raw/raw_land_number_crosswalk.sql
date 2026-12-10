{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='land_number_crosswalk' in var('scoped_ods_items', [])) }}
{# 住居表示と土地の地番の対照表。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_land_number_crosswalk.parquet')
