-- 子育て関連施設の利用状況。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年度" as fiscal_year,
    "施設名" as facility_name,
    "区分" as division,
    "対象" as target,
    "月" as month,
    "利用者数" as users,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_childcare_childcare_facility_users') }}
