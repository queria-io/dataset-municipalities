-- 在宅医療相談窓口相談件数
select
    year,
    consultations_total,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_home_care_consultations') }}
