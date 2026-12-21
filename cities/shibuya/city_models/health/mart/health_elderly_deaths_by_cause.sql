-- 後期高齢者医療保険 主な死因別にみた死亡数
select
    year,
    target,
    deaths,
    cause_of_death,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_elderly_deaths_by_cause') }}
