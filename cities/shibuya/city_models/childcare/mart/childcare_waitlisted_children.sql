-- 待機児童数
select
    year_month,
    attribute,
    value,
    object_id,
    arcgis_item_id
from {{ ref('stg_childcare_waitlisted_children') }}
