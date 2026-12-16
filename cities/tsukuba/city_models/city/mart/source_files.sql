{# 取得したファイルの一覧。1 行が 1 つのファイル。
   市の HP は差し替えのたびに前のファイルを消すので、過去に取得したファイルの行も残す。
   前の版にある sha256 は入れ直さない（行の中身は、そのファイルを初めて取得したときのまま） #}
{{ config(materialized='incremental', incremental_strategy='append', on_schema_change='fail') }}

SELECT * EXCLUDE (paths)
FROM {{ ref('stg_tsukuba_source_file') }}
{% if is_incremental() %}
WHERE sha256 NOT IN (SELECT sha256 FROM {{ this }})
{% endif %}
{# 同じ中身のファイルが別の URL にも置かれていることがある。最初の URL の行だけ残す #}
QUALIFY row_number() OVER (PARTITION BY sha256 ORDER BY source_url) = 1
ORDER BY source_url
