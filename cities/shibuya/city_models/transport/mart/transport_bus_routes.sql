-- 渋谷周辺バス路線
select
    business_operator,
    route_name,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_transport_bus_routes') }}
