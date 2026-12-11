{# 自治体（都道府県・市区町村）× 項目のすべての組。ファイルが無い組や、まだ作っていない自治体は段階 0 にする #}
select
    m.local_government_code,
    m.name,
    m.prefecture,
    m.level,
    i.item,
    coalesce(c.stage, 0) as stage,
    coalesce(c.stale, false) as stale,
    c.url,
    c.modified,
    coalesce(c.rows, 0) as rows,
    c.local_government_code is not null as checked
from {{ ref('stg_municipality') }} as m
cross join {{ ref('stg_item') }} as i
left join {{ ref('stg_checks_coverage') }} as c using (local_government_code, item)
