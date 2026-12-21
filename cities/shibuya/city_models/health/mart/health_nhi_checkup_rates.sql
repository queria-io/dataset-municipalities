-- 国民健康保険 健診受診率
select
    year,
    screening_rate_percent,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_nhi_checkup_rates') }}
