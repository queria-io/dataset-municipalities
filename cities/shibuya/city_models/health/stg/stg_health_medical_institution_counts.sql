-- 医療機関等の数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "属性" as attribute,
    "対象" as target,
    "値" as value,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_medical_institution_counts') }}
