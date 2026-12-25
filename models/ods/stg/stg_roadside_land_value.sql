{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='roadside_land_value' in var('scoped_ods_items', [])) }}
select * replace (cast("fiscal_year" as INTEGER) as "fiscal_year", cast("price_survey_date" as DATE) as "price_survey_date", cast("adjustment_date" as DATE) as "adjustment_date", cast("price" as BIGINT) as "price", cast("is_land_readjustment" as BOOLEAN) as "is_land_readjustment") rename ("出典URL" as source_url, "直した箇所" as corrections) from {{ ref('raw_roadside_land_value') }}
