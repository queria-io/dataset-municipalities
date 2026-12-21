-- 渋谷区安全安心パトロールの指導実績
select
    division,
    jurisdiction,
    date,
    time_slot,
    day_of_week,
    prefecture,
    city,
    full_address,
    type,
    reports,
    notes,
    count,
    object_id,
    arcgis_item_id
from {{ ref('stg_public_safety_patrol_guidance') }}
