-- 介護保険 要介護・要支援認定者数
select
    data_category,
    data_type,
    data_division,
    fiscal_year,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_welfare_long_term_care_certified_persons') }}
