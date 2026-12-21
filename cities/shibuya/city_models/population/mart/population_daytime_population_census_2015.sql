-- 平成27年国勢調査 昼間人口・夜間人口（町丁目の地図）
select
    chome_name,
    daytime_population,
    nighttime_population,
    daytime_nighttime_population_ratio,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_population_daytime_population_census_2015') }}
