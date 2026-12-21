-- 防災無線の設置場所一覧
select
    local_government_code,
    row_number,
    installation_place,
    name_kana,
    name_en,
    parent_child_division,
    address_local_government_code,
    full_address,
    prefecture,
    city,
    street_address,
    city_block,
    building_name,
    latitude,
    longitude,
    notes,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_disaster_prevention_emergency_radios') }}
