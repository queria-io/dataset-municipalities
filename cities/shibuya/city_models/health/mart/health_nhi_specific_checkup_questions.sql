-- 国民健康保険 特定健康診査の設問
select
    question,
    questionnaire_item,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_nhi_specific_checkup_questions') }}
