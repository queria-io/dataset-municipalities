-- 主な公共施設の入場者数
select
    facility_code,
    facility_name,
    date,
    time_from,
    time_to,
    entries,
    exits,
    object_id,
    arcgis_item_id
from {{ ref('stg_people_flow_facility_visitors') }}
