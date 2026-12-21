-- 国民健康保険 特定健康診査の回答集計。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年度" as fiscal_year,
    "集計単位" as aggregation_unit,
    "分類" as category,
    "設問" as question,
    "項目" as item,
    "回答者数_総計" as respondents_total,
    "該当率____総計" as applicable_rate_total_percent,
    "回答者数_男性" as respondents_male,
    "該当率____男性" as applicable_rate_male_percent,
    "回答者数_女性" as respondents_female,
    "該当率____女性" as applicable_rate_female_percent,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_nhi_specific_checkup_answers') }}
