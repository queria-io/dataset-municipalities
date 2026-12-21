-- 渋谷周辺バス停
select
    bus_stop_name,
    business_operator,
    route_name,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_transport_bus_stops') }}
