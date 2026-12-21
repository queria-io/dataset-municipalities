-- 渋谷区で発生した刑法犯数
select
    data_year,
    city,
    chome_name,
    offense_type,
    modus_operandi,
    offenses,
    object_id,
    arcgis_item_id
from {{ ref('stg_public_safety_criminal_offenses') }}
