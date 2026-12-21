-- ハチ公バス路線。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "route_id" as route_id,
    "route_name" as route_name,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_community_bus_routes') }}
