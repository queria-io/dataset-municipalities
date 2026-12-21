-- 後期高齢者医療保険 主な死因別にみた死亡数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "対象" as target,
    "死亡数" as deaths,
    "死因" as cause_of_death,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_elderly_deaths_by_cause') }}
