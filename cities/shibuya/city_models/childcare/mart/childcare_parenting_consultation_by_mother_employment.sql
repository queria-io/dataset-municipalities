-- 子育てに関する相談先（母親の就業状況別）
select
    division,
    attribute,
    respondents_or_rate,
    object_id,
    arcgis_item_id
from {{ ref('stg_childcare_parenting_consultation_by_mother_employment') }}
