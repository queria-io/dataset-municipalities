-- Location Analyzer による通行人口（年代別）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "名称" as name,
    "種別" as type,
    "年" as year,
    "月" as month,
    "年代" as age_group,
    "人数_の合計" as people_total,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_people_flow_passing_population_by_age') }}
