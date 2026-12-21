-- 介護保険 納付方法別・所得段階別の被保険者数
select
    data_category,
    data_type,
    data_division,
    fiscal_year,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_welfare_long_term_care_insured_by_income') }}
