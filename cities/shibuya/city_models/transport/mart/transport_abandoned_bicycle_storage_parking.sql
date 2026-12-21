-- 放置自転車集積場と駐輪場の対応表
select
    facility_name_in_data,
    facility_name,
    operator,
    object_id,
    arcgis_item_id
from {{ ref('stg_transport_abandoned_bicycle_storage_parking') }}
