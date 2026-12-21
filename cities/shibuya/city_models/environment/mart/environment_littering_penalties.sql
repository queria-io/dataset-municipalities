-- ポイ捨て過料処分の実績
select
    year,
    month,
    day,
    day_of_week,
    area_name,
    age_group,
    nationality,
    time_slot,
    garbage_type,
    object_id,
    arcgis_item_id
from {{ ref('stg_environment_littering_penalties') }}
