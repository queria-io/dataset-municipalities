{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='town_population' in var('scoped_ods_items', [])) }}
select * from {{ ref('stg_town_population') }}
