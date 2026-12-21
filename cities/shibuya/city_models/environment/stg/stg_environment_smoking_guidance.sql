-- 分煙対策 指導と過料処分の活動実績。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年度" as fiscal_year,
    "月" as month,
    "日" as day,
    "指導員_啓発員" as patrol_staff_type,
    "データ種別" as data_type,
    "値区分" as value_type,
    "値" as value,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_environment_smoking_guidance') }}
