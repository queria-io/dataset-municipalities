-- がん検診受診率。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "受診率___" as screening_rate_percent,
    "種類" as kind,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_cancer_screening_rates') }}
