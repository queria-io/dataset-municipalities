{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
select * from {{ ref('raw_residential_address') }}
