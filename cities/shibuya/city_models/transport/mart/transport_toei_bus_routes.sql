-- 都バス路線
select
    route_id,
    route_name,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_transport_toei_bus_routes') }}
