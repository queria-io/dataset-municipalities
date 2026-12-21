-- 渋谷周辺バス路線。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "N07_002" as business_operator,
    "N07_003" as route_name,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_bus_routes') }}
