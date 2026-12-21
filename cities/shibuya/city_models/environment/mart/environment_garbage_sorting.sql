-- ごみの分別方法一覧
select
    local_government_code,
    row_number,
    item_initial,
    item,
    sorting_category,
    notes_for_disposal,
    fee_type,
    fee,
    fee_notes,
    notes,
    object_id,
    arcgis_item_id
from {{ ref('stg_environment_garbage_sorting') }}
