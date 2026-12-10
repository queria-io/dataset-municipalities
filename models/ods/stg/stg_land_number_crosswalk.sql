{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='land_number_crosswalk' in var('scoped_ods_items', [])) }}
select * replace (cast("reference_date" as DATE) as "reference_date") rename ("出典URL" as source_url, "直した箇所" as corrections) from {{ ref('raw_land_number_crosswalk') }}
