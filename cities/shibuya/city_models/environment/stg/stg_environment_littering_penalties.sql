-- ポイ捨て過料処分の実績。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "月" as month,
    "日" as day,
    "曜日" as day_of_week,
    "エリア" as area_name,
    "年代" as age_group,
    "国籍" as nationality,
    "時間帯" as time_slot,
    "ごみ種類" as garbage_type,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_environment_littering_penalties') }}
