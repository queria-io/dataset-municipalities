-- 渋谷区の世帯数（町丁目・四半期ごと）
select
    data_month,
    local_government_code,
    prefecture,
    city,
    chome_name,
    chome_code,
    households_total,
    households_japanese,
    object_id,
    arcgis_item_id
from {{ ref('stg_population_households_by_town') }}
