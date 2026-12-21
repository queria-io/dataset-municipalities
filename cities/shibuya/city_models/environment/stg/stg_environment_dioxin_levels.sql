-- ダイオキシン類濃度。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "測定カテゴリ分類" as measurement_category,
    "単位" as unit,
    "測定地点" as measurement_point,
    "年度" as fiscal_year,
    "測定値" as measured_value,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_environment_dioxin_levels') }}
