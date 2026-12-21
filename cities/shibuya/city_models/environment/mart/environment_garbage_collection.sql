-- ごみ収集量
select
    local_government_code,
    date,
    year,
    month,
    day,
    fiscal_year,
    garbage_type,
    garbage_tons,
    notes,
    object_id,
    arcgis_item_id
from {{ ref('stg_environment_garbage_collection') }}
