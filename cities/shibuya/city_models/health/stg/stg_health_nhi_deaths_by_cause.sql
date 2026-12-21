-- 国民健康保険 主な死因別にみた死亡数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "対象" as target,
    "死因" as cause_of_death,
    "死亡数" as deaths,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_nhi_deaths_by_cause') }}
