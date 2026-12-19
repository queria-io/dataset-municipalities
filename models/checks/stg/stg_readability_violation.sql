select
    lg_code as local_government_code,
    item,
    url,
    rule_id,
    sheet,
    cell_range,
    description
from {{ ref('raw_readability_violation') }}
