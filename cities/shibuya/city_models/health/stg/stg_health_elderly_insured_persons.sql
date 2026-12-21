-- 後期高齢者医療保険 被保険者数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "被保険者数" as insured_persons,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_elderly_insured_persons') }}
