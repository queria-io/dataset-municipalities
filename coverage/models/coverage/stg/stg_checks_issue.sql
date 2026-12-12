{# 市区町村のデータセットのバージョンによって型が違うので、ここでそろえる #}
select * replace (cast("count" as integer) as "count", cast(fixed as boolean) as fixed)
from {{ ref('raw_checks_issue') }}
