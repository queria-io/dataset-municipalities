-- 子育て関連施設一覧＆ひろば
select
    local_government_code,
    category,
    facility_name,
    full_address,
    building_name,
    phone_number,
    fax_number,
    object_id,
    arcgis_item_id
from {{ ref('stg_childcare_childcare_facilities') }}
