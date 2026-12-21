-- 国民健康保険 特定健康診査の回答集計
select
    fiscal_year,
    aggregation_unit,
    category,
    question,
    item,
    respondents_total,
    applicable_rate_total_percent,
    respondents_male,
    applicable_rate_male_percent,
    respondents_female,
    applicable_rate_female_percent,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_nhi_specific_checkup_answers') }}
