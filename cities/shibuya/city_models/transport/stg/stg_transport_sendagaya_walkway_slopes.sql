-- 千駄ヶ谷駅周辺の歩行路と勾配。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "link_id" as link_id,
    "start_id" as start_node_id,
    "end_id" as end_node_id,
    "distance" as distance_meters,
    "rt_struct" as route_structure,
    "route_type" as route_type,
    "direction" as direction,
    "width" as width,
    "vtcl_slope" as vertical_slope,
    "lev_diff" as level_difference,
    "tfc_signal" as traffic_signal,
    "tfc_s_type" as traffic_signal_type,
    "brail_tile" as braille_blocks,
    "elevator" as elevator,
    "roof" as roof,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_sendagaya_walkway_slopes') }}
