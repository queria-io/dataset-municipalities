-- 後期高齢者医療保険 健診質問票回答結果
select
    question_text,
    year,
    choice,
    answers,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_elderly_checkup_questionnaire') }}
