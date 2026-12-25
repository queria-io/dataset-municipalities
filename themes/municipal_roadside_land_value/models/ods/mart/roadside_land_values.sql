{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
select * from {{ ref('stg_roadside_land_value') }}
