-- 渋谷区の人口（町丁目別）
select
    data_month,
    local_government_code,
    prefecture,
    city,
    chome_name,
    chome_code,
    population_total,
    population_male,
    population_female,
    object_id,
    arcgis_item_id
from {{ ref('stg_population_population_by_town') }}
