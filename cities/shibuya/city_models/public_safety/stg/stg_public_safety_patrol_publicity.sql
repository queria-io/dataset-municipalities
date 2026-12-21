-- 渋谷区安全安心パトロールの広報実績。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "区分" as division,
    "管轄" as jurisdiction,
    "日付" as date,
    "曜日" as day_of_week,
    "地区" as district,
    "郵便番号" as postal_code,
    "種別" as type,
    "備考" as notes,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_public_safety_patrol_publicity') }}
