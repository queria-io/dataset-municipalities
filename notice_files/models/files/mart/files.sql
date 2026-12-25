select * from {{ ref('stg_file') }}
order by local_government_code, url, retrieved_at
