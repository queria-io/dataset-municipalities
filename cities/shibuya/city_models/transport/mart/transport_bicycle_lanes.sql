-- 自転車走行空間マップ
select
    feature_id,
    full_address,
    built_year,
    lane_type,
    length_meters,
    shape_length_original,
    geometry,
    arcgis_item_id
from {{ ref('stg_transport_bicycle_lanes') }}
