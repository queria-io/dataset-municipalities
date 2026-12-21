-- 商店会一覧
select
    local_government_code,
    row_number,
    name,
    name_kana,
    name_en,
    address_local_government_code,
    full_address,
    prefecture,
    city,
    street_address,
    city_block,
    building_name,
    latitude,
    longitude,
    url,
    notes,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_facilities_shopping_streets') }}
