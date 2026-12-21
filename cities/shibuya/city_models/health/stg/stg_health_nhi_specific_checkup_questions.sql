-- 国民健康保険 特定健康診査の設問。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "設問" as question,
    "質問票項目" as questionnaire_item,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_nhi_specific_checkup_questions') }}
