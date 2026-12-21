-- ハッピーマザー出産助成金支給件数・支給額。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年度" as fiscal_year,
    "月" as month,
    "区分" as division,
    "支給件数" as payments,
    "支給金額" as payment_amount,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_welfare_childbirth_grants') }}
