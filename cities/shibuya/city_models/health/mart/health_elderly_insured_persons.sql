-- 後期高齢者医療保険 被保険者数
select
    year,
    insured_persons,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_elderly_insured_persons') }}
