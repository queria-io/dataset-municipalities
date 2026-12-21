-- 駐輪場の入出庫台数記録（サイカパーキング運営の駐輪場）
select
    fiscal_year,
    data_month,
    parking_name,
    vehicle_type,
    value_type,
    value,
    operator,
    object_id,
    arcgis_item_id
from {{ ref('stg_transport_bicycle_parking_usage_saika') }}
