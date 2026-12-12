{# 市区町村のデータセットのバージョンによって型が違うので、ここでそろえる #}
select * replace (cast(modified as date) as modified)
from {{ ref('raw_checks_source') }}
