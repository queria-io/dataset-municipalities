-- 公有財産現在高
select
    data_date,
    division,
    value_yen,
    quantity,
    unit,
    notes,
    object_id,
    arcgis_item_id
from {{ ref('stg_finance_public_property') }}
