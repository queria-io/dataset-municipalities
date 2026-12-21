-- 人口分布（町丁目の地図）
select
    chome_name,
    population_0_14,
    population_15_64,
    population_65_and_over,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_population_population_distribution_map') }}
