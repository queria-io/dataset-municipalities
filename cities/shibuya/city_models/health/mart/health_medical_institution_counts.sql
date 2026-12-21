-- 医療機関等の数
select
    year,
    attribute,
    target,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_medical_institution_counts') }}
