-- 渋谷区の施設・事業所
select
    local_government_code,
    city_and_county,
    office_name,
    full_address,
    longitude,
    latitude,
    phone_number,
    available_hours_notes,
    service_type,
    district,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_facilities_offices_and_facilities') }}
