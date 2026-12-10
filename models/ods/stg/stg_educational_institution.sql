{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
select * rename ("出典URL" as source_url, "直した箇所" as corrections) from {{ ref('raw_educational_institution') }}
