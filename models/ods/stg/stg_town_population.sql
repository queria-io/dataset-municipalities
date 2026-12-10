{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{{ config(enabled='town_population' in var('scoped_ods_items', [])) }}
select * replace (cast("reference_date" as DATE) as "reference_date", cast("population" as BIGINT) as "population", cast("households" as BIGINT) as "households") rename ("出典URL" as source_url, "直した箇所" as corrections) from {{ ref('raw_town_population') }}
