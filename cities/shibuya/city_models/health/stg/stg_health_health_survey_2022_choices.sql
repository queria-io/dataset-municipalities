-- 令和4年度 渋谷区健康づくり区民意識調査 回答選択肢一覧。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "設問" as question,
    "回答" as answer,
    "回答番号" as answer_number,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_health_survey_2022_choices') }}
