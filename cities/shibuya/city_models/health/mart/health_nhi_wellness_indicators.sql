-- 国民健康保険 ウェルネス推進の指標
select
    fiscal_year,
    record_type,
    aggregation_unit,
    attribute,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_nhi_wellness_indicators') }}
