-- 子育て関連施設の利用状況
select
    fiscal_year,
    facility_name,
    division,
    target,
    month,
    users,
    object_id,
    arcgis_item_id
from {{ ref('stg_childcare_childcare_facility_users') }}
