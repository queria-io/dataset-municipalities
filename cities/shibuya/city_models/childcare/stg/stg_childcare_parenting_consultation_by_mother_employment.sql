-- 子育てに関する相談先（母親の就業状況別）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "区分" as division,
    "属性" as attribute,
    "回答者数あるいは回答割合___" as respondents_or_rate,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_childcare_parenting_consultation_by_mother_employment') }}
