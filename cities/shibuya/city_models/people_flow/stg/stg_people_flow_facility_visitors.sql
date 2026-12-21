-- 主な公共施設の入場者数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "施設コード" as facility_code,
    "施設名称" as facility_name,
    "日付" as date,
    "時刻_FROM" as time_from,
    "時刻_TO" as time_to,
    "入館数" as entries,
    "退館数" as exits,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_people_flow_facility_visitors') }}
