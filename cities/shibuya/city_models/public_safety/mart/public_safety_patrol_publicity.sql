-- 渋谷区安全安心パトロールの広報実績
select
    division,
    jurisdiction,
    date,
    day_of_week,
    district,
    postal_code,
    type,
    notes,
    object_id,
    arcgis_item_id
from {{ ref('stg_public_safety_patrol_publicity') }}
