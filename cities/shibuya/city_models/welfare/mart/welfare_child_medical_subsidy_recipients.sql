-- 子ども医療費助成の受給者数
select
    school_age,
    recipients,
    fiscal_year,
    object_id,
    arcgis_item_id
from {{ ref('stg_welfare_child_medical_subsidy_recipients') }}
