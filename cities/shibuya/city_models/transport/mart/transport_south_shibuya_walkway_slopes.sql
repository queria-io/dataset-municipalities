-- 渋谷南部の歩行路と勾配
select
    feature_id,
    link_id,
    start_node_id,
    end_node_id,
    route_structure,
    route_type,
    direction,
    width,
    vertical_slope,
    level_difference,
    traffic_signal,
    traffic_signal_type,
    braille_blocks,
    elevator,
    roof,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_transport_south_shibuya_walkway_slopes') }}
