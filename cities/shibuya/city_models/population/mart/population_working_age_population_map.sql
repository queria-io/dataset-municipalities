-- 国勢調査 生産年齢人口（町丁目の地図）
select
    feature_id,
    chome_name,
    population_0_14,
    population_15_64,
    population_65_and_over,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_population_working_age_population_map') }}
