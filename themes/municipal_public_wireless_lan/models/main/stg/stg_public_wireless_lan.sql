{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
select * from {{ ref('raw_public_wireless_lan') }}
