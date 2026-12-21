-- ハチ公バスの利用者数
select
    local_government_code,
    year,
    fiscal_year,
    month,
    bus_name,
    route,
    users,
    notes,
    object_id,
    arcgis_item_id
from {{ ref('stg_transport_community_bus_passengers_by_stop') }}
