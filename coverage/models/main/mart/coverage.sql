{# 市区町村 × 項目のすべての組。ファイルが無い組や、まだ作っていない市区町村は段階 0 にする #}
select
    m.lg_code,
    m.name,
    m.prefecture,
    i.item,
    coalesce(c.stage, 0) as stage,
    coalesce(c.stale, false) as stale,
    c.url,
    c.modified,
    coalesce(c.rows, 0) as rows
from {{ ref('stg_municipality') }} as m
cross join {{ ref('stg_item') }} as i
left join {{ ref('stg_checks_coverage') }} as c using (lg_code, item)
