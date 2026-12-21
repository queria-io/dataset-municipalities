-- 介護保険 介護給付・予防給付のサービス別実績額。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "データ分類" as data_category,
    "データ種別" as data_type,
    "データ区分" as data_division,
    "年度" as fiscal_year,
    "値" as value,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_welfare_long_term_care_benefits_by_service') }}
