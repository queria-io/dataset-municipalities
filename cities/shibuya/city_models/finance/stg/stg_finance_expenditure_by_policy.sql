-- 政策別の歳出決算額。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "全国地方公共団体コード" as local_government_code,
    "会計年度_西暦" as fiscal_year,
    "会計年度_和暦" as fiscal_year_japanese,
    "政策分野コード_渋谷区長期基本計画" as policy_area_code,
    "政策分野_渋谷区長期基本計画" as policy_area,
    "施策コード" as measure_code,
    "政策" as policy,
    "施策分類" as measure_category,
    "会計区分" as account_type,
    "決算額_千円" as settled_amount_thousand_yen,
    "決算額_円" as settled_amount_yen,
    "主な事業等" as main_projects,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_finance_expenditure_by_policy') }}
