-- 国勢調査 生産年齢人口（町丁目の地図）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "FID" as feature_id,
    "S_NAME" as chome_name,
    "pop14minus" as population_0_14,
    "pop15to64" as population_15_64,
    "pop65plus" as population_65_and_over,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_population_working_age_population_map') }}
