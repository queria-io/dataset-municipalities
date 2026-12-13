select
    lg_code as local_government_code,
    item,
    url,
    cast(level as integer) as level,
    cast(score as integer) as score,
    cast(passed as integer) as passed,
    cast(total as integer) as total,
    cast(not_run as integer) as not_run,
    cast(forced_zero as boolean) as forced_zero
from {{ ref('raw_readability') }}
