-- ダイオキシン類濃度
select
    measurement_category,
    unit,
    measurement_point,
    fiscal_year,
    measured_value,
    object_id,
    arcgis_item_id
from {{ ref('stg_environment_dioxin_levels') }}
