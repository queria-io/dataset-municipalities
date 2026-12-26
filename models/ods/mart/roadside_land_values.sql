{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='roadside_land_value' in var('scoped_ods_items', [])) }}
select * from {{ ref('stg_roadside_land_value') }}
