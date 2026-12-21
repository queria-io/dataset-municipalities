-- 渋谷区内の出張・車いす対応の理美容室
select
    category,
    number,
    wheelchair_accessible,
    home_visit,
    shop_name,
    district,
    chome_name,
    address_for_map,
    full_address,
    latitude,
    longitude,
    phone_number,
    phone_number_original,
    object_id,
    geometry,
    arcgis_item_id
from {{ ref('stg_welfare_visiting_barber_shops') }}
