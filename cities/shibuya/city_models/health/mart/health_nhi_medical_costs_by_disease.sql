-- 国民健康保険 疾病別医療費
select
    year,
    target,
    main_disease,
    medical_cost_per_insured_yen,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_nhi_medical_costs_by_disease') }}
