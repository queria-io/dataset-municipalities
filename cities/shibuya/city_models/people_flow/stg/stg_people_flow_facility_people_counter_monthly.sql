-- 主な施設利用概況（人数カウンター、月ごとの公開分）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    make_timestamp("日時" * 1000) as recorded_at,
    "日付" as date,
    "時刻" as time,
    "時刻2" as time_2,
    "施設名称" as facility_name,
    "入館数" as entries,
    "退館数" as exits,
    "滞留数" as occupancy,
    "平均滞留人数" as average_occupancy,
    "平均滞留時間" as average_stay_minutes,
    "最大滞留人数" as max_occupancy,
    "最大滞留時刻" as max_occupancy_time,
    "施設コード" as facility_code,
    "ObjectId" as object_id,
    "入館" as entries_2,
    "退館" as exits_2,
    "滞留" as occupancy_2,
    "ObjectId2" as object_id_2,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_people_flow_facility_people_counter_monthly') }}
