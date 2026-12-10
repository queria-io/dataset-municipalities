select
    lg_code as local_government_code,
    item,
    label,
    nullif(column_name, '') as column_name,
    cast(count as integer) as count,
    message,
    cast(fixed as boolean) as fixed
from {{ ref('raw_issue') }}
