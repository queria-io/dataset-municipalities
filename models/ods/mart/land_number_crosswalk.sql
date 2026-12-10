{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='land_number_crosswalk' in var('scoped_ods_items', [])) }}
select * from {{ ref('stg_land_number_crosswalk') }}
