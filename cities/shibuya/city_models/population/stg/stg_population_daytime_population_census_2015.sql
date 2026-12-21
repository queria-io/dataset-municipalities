-- 平成27年国勢調査 昼間人口・夜間人口（町丁目の地図）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "町丁目" as chome_name,
    "昼間人口" as daytime_population,
    "夜間人口" as nighttime_population,
    "昼夜間人口比" as daytime_nighttime_population_ratio,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_population_daytime_population_census_2015') }}
