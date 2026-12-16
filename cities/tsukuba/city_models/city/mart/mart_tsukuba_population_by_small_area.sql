SELECT
    * EXCLUDE (source_path),
    {{ tsukuba_source_sha256('source_path') }} AS source_sha256
FROM {{ ref('stg_tsukuba_population') }}
