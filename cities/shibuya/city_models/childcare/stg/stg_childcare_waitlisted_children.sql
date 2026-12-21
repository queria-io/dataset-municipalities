-- 待機児童数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年月" as year_month,
    "属性" as attribute,
    "値" as value,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_childcare_waitlisted_children') }}
