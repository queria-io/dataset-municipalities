-- 自転車走行空間マップ。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "FID" as feature_id,
    "住所" as full_address,
    "整備年" as built_year,
    "整備形" as lane_type,
    "延長" as length_meters,
    "Shape_Leng" as shape_length_original,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_bicycle_lanes') }}
