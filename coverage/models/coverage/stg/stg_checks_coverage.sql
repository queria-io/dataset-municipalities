{# 市区町村のデータセットのバージョンによって型が違うので、ここでそろえる #}
select
    local_government_code,
    item,
    cast(stage as integer) as stage,
    cast(stale as boolean) as stale,
    url,
    cast(modified as date) as modified,
    cast(rows as integer) as rows
from {{ ref('raw_checks_coverage') }}
