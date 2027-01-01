-- raw_source_files を mart から読むための stg。取得時刻の列名だけ付け替える
SELECT * RENAME (fetched_at AS retrieved_at) FROM {{ ref('raw_procurement_source_files') }}
