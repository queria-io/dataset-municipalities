-- 主な施設利用概況（人数カウンター、月ごとの公開分）
select
    recorded_at,
    date,
    time,
    time_2,
    facility_name,
    entries,
    exits,
    occupancy,
    average_occupancy,
    average_stay_minutes,
    max_occupancy,
    max_occupancy_time,
    facility_code,
    object_id,
    entries_2,
    exits_2,
    occupancy_2,
    object_id_2,
    arcgis_item_id
from {{ ref('stg_people_flow_facility_people_counter_monthly') }}
