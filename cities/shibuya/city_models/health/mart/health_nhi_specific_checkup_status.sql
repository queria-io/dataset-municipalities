-- 国民健康保険 特定健康診査の受診状況
select
    fiscal_year,
    record_type,
    sex,
    age,
    checkup_examinees,
    checkup_eligible_persons,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_nhi_specific_checkup_status') }}
