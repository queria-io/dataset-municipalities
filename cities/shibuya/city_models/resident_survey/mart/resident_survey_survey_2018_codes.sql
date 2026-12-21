-- 平成30年度 区民意識調査 コード表
select
    question_choice_id,
    question_id,
    choice_id,
    question_choice_text,
    feature_id,
    arcgis_item_id
from {{ ref('stg_resident_survey_survey_2018_codes') }}
