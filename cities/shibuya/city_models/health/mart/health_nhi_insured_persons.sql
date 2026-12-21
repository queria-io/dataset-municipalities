-- 国民健康保険 被保険者数
select
    year,
    insured_persons,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_nhi_insured_persons') }}
