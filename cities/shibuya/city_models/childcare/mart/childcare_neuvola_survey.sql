-- ネウボラアンケート
select
    question,
    answer,
    age_group,
    selection_rate_percent,
    object_id,
    arcgis_item_id
from {{ ref('stg_childcare_neuvola_survey') }}
