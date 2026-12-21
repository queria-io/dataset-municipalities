-- 放置自転車の撤去活動実績
select
    fiscal_year,
    data_month,
    storage_site_name,
    vehicle_type,
    value_type,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_transport_abandoned_bicycle_removals') }}
