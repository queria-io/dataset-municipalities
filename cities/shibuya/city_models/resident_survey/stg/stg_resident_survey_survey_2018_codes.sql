-- 平成30年度 区民意識調査 コード表。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "質問ID_選択肢ID" as question_choice_id,
    "質問ID" as question_id,
    "選択肢ID" as choice_id,
    "質問内容_選択肢内容" as question_choice_text,
    "FID" as feature_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_resident_survey_survey_2018_codes') }}
