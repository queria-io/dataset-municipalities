-- 分煙対策 指導と過料処分の活動実績
select
    fiscal_year,
    month,
    day,
    patrol_staff_type,
    data_type,
    value_type,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_environment_smoking_guidance') }}
