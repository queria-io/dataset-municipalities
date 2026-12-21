-- ひとり親家庭等手当の受給者数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "種別" as type,
    "受給者数" as recipients,
    "年度" as fiscal_year,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_welfare_single_parent_allowance_recipients') }}
