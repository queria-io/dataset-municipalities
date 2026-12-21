-- ネウボラ利用状況。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "区分" as division,
    "分類" as category,
    "年度" as fiscal_year,
    "月" as month,
    "人数または回数" as count,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_childcare_neuvola_usage') }}
