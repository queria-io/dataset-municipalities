-- 国民健康保険 主な死因別にみた死亡数
select
    year,
    target,
    cause_of_death,
    deaths,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_nhi_deaths_by_cause') }}
