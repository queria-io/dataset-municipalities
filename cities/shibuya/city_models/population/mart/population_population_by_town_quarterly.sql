-- 渋谷区の人口（町丁目・住民種別・年齢幅・性別・四半期ごと）
select
    data_month,
    local_government_code,
    prefecture,
    city,
    chome_name,
    chome_code,
    resident_type,
    age_range,
    population_total,
    population_female,
    population_male,
    population_other_sex,
    object_id,
    arcgis_item_id
from {{ ref('stg_population_population_by_town_quarterly') }}
