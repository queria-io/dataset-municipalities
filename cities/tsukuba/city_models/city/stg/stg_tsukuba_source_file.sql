SELECT * RENAME (url AS source_url)
FROM {{ ref('raw_tsukuba_source_file') }}
