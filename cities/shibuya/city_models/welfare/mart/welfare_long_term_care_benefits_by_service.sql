-- 介護保険 介護給付・予防給付のサービス別実績額
select
    data_category,
    data_type,
    data_division,
    fiscal_year,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_welfare_long_term_care_benefits_by_service') }}
