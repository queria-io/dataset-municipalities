select
    lg_code as local_government_code,
    item,
    cast(stage as integer) as stage,
    cast(stale as boolean) as stale,
    nullif(url, '') as url,
    cast(modified as date) as modified,
    cast(rows as integer) as rows
from {{ ref('raw_coverage') }}
