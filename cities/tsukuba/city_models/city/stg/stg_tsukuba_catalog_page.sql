{# 一覧の行（raw_tsukuba_catalog_page）の列をそのまま渡す #}
SELECT
    row_no,
    category,
    title,
    license,
    release_date,
    page_url,
    http_status
FROM {{ ref('raw_tsukuba_catalog_page') }}
