-- 渋谷区の世帯数（町丁目・住民種別・四半期ごと）
select
    data_month,
    local_government_code,
    prefecture,
    city,
    chome_name,
    chome_code,
    households_total,
    households_foreign,
    households_japanese,
    households_mixed_nationality,
    object_id,
    arcgis_item_id
from {{ ref('stg_population_households_by_town_quarterly') }}
