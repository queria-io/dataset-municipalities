select
    local_government_code,
    kind,
    url,
    nullif(title, '') as title,
    nullif(page_url, '') as page_url,
    sha256,
    bytes,
    media_type,
    cast(retrieved_at as timestamptz) as retrieved_at,
    nullif(etag, '') as etag,
    nullif(last_modified, '') as last_modified
from {{ ref('raw_file') }}
