{# 掲載ページに置かれたファイルを 1 行に。ファイルの中身は source_files の sha256 で引く #}
SELECT * FROM {{ ref('stg_tsukuba_catalog_file') }}
ORDER BY page_url, file_url
