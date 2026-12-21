-- 渋谷区安全安心パトロールの指導実績。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "区分" as division,
    "管轄" as jurisdiction,
    "日付" as date,
    "時間帯" as time_slot,
    "曜日" as day_of_week,
    "都道府県" as prefecture,
    "市区町村" as city,
    "住所" as full_address,
    "種別" as type,
    "通報" as reports,
    "備考" as notes,
    "人数又は台数" as count,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_public_safety_patrol_guidance') }}
