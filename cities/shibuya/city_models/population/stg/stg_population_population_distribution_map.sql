-- 人口分布（町丁目の地図）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "町丁目" as chome_name,
    "人口_0_14歳_" as population_0_14,
    "人口_15_64歳_" as population_15_64,
    "人口_65歳以上_" as population_65_and_over,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_population_population_distribution_map') }}
