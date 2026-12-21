-- 子ども医療費助成の受給者数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "学齢期" as school_age,
    "受給者数" as recipients,
    "年度" as fiscal_year,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_welfare_child_medical_subsidy_recipients') }}
