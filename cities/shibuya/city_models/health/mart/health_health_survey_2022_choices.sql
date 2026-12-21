-- 令和4年度 渋谷区健康づくり区民意識調査 回答選択肢一覧
select
    question,
    answer,
    answer_number,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_health_survey_2022_choices') }}
