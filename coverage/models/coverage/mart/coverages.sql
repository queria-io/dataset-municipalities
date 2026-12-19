{# 自治体（都道府県・市区町村）× 項目のすべての組。状況は main.py が判定とカタログの調査から導く。段階は状況に移るまで残す #}
select
    m.local_government_code,
    m.name,
    m.prefecture,
    m.level,
    i.item,
    s.status,
    s.conformance,
    s.marks,
    coalesce(c.stage, 0) as stage,
    coalesce(c.stale, false) as stale,
    c.url,
    c.modified,
    coalesce(c.rows, 0) as rows,
    c.local_government_code is not null as checked
from {{ ref('stg_municipality') }} as m
cross join {{ ref('stg_item') }} as i
left join {{ ref('stg_checks_coverage') }} as c using (local_government_code, item)
left join {{ ref('stg_status') }} as s using (local_government_code, item)
