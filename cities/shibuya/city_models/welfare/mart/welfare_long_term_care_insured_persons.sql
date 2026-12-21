-- 介護保険 被保険者数の概要
select
    data_category,
    data_type,
    data_division,
    fiscal_year,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_welfare_long_term_care_insured_persons') }}
