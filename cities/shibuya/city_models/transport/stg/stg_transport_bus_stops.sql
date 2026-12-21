-- 渋谷周辺バス停。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "P11_001" as bus_stop_name,
    "P11_003_1" as business_operator,
    "P11_004_1" as route_name,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_bus_stops') }}
