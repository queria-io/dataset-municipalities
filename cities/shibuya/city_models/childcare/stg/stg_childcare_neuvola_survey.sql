-- ネウボラアンケート。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "設問" as question,
    "回答" as answer,
    "年齢層" as age_group,
    "選択率___" as selection_rate_percent,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_childcare_neuvola_survey') }}
