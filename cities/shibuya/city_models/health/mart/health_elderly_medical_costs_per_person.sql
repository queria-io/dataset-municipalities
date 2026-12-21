-- 後期高齢者医療保険 被保険者一人あたりの医療費
select
    year,
    medical_cost_per_insured_yen,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_elderly_medical_costs_per_person') }}
