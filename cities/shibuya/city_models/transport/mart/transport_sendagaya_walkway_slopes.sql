-- 千駄ヶ谷駅周辺の歩行路と勾配
select
    link_id,
    start_node_id,
    end_node_id,
    distance_meters,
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
from {{ ref('stg_transport_sendagaya_walkway_slopes') }}
