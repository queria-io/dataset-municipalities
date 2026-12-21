-- 資源回収量
select
    local_government_code,
    year,
    month,
    fiscal_year,
    recyclable_type,
    recyclables_kg,
    notes,
    object_id,
    arcgis_item_id
from {{ ref('stg_environment_recyclables_collection') }}
