-- 国民健康保険 健診受診率。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "受診率___" as screening_rate_percent,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_nhi_checkup_rates') }}
