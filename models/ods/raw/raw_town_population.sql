{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='town_population' in var('scoped_ods_items', [])) }}
{# 町丁・地区別の人口と世帯数。scripts/build_city.py が直したあとの行を書く #}

select * from read_parquet('build/ods_town_population.parquet')
