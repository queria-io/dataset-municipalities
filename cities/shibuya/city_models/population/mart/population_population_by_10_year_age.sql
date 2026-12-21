-- 渋谷区の人口（10歳階級別）
select
    data_month,
    local_government_code,
    prefecture,
    city,
    area_name,
    resident_type,
    age_group_10_years,
    population_total,
    population_male,
    population_female,
    object_id,
    arcgis_item_id
from {{ ref('stg_population_population_by_10_year_age') }}
