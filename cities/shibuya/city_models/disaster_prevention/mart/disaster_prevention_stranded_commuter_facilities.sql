-- 帰宅困難者受入施設一覧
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
    designated_fiscal_year,
    notes,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_disaster_prevention_stranded_commuter_facilities') }}
