{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='roadside_land_value' in var('scoped_ods_items', [])) }}
{# 固定資産税路線価。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_roadside_land_value.parquet')
