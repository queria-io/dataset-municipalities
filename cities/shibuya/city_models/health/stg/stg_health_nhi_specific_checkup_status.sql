-- 国民健康保険 特定健康診査の受診状況。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年度" as fiscal_year,
    "レコード種別" as record_type,
    "性別" as sex,
    "年齢" as age,
    "健診受診者数" as checkup_examinees,
    "健診対象者" as checkup_eligible_persons,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_nhi_specific_checkup_status') }}
