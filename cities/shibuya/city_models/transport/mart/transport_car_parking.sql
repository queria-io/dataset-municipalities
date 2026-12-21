-- 公共の自動車駐車場一覧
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
    phone_number,
    operator,
    notes,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_transport_car_parking') }}
