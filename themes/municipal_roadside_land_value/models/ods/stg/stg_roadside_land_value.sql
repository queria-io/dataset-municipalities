{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
select * from {{ ref('raw_roadside_land_value') }}
