-- 在宅医療相談窓口相談件数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "総相談件数" as consultations_total,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_home_care_consultations') }}
