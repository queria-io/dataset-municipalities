{# 原本の一覧のステージング。 #}

select
    table_name,
    package_id,
    resource_name,
    source_url,
    page_url,
    period,
    sha256,
    cast(bytes as bigint) as bytes,
    cast(first_seen_at as timestamptz) as first_seen_at,
    cast(last_seen_at as timestamptz) as last_seen_at
from {{ ref('raw_construction_source_files') }}
