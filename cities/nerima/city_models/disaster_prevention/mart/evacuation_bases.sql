-- 避難拠点（練馬区立小中学校に設置される拠点）
select
    name,
    address,
    lat as latitude,
    lon as longitude,
    geo_lat as geo_latitude,
    geo_lon as geo_longitude,
    geo_source,
    geo_level,
    {{ ods_geometry() }} as geometry,
    extras,
    source_title,
    source_url,
    source_page
from {{ ref('stg_evacuation_base') }}
