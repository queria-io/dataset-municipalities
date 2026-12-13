select
    lg_code as local_government_code,
    item,
    url,
    rule_id,
    cast(level as integer) as level,
    cast(run as boolean) as run,
    cast(passed as boolean) as passed,
    severity,
    cast(violations as integer) as violations
from {{ ref('raw_readability_rule') }}
