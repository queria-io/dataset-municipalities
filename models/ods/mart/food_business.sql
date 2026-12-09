{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
select * from {{ ref('stg_food_business') }}
