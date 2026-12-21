-- 後期高齢者医療保険 健診質問票回答結果。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "設問文" as question_text,
    "年" as year,
    "選択肢" as choice,
    "回答数" as answers,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_elderly_checkup_questionnaire') }}
