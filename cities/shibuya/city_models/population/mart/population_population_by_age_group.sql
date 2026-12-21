-- 渋谷区の人口（年齢生産区分別）
select
    data_month,
    local_government_code,
    prefecture,
    city,
    area_name,
    resident_type,
    age_group_3,
    population_total,
    population_male,
    population_female,
    object_id,
    arcgis_item_id
from {{ ref('stg_population_population_by_age_group') }}
