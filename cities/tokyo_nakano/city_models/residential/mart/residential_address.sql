{{ config(schema='ods') }}

with frontage as (
    select town_code, source_block_number,
           ST_ConvexHull(ST_Collect(list(ST_Point(easting, northing)))) as hull
    from {{ ref('frontage_point') }}
    group by town_code, source_block_number
), signs as (
    select distinct town_code, town_name, block_number, easting, northing
    from {{ ref('street_block') }}
), town_names as (
    select town_code, list(distinct town_name order by town_name) as candidate_town_names
    from signs
    group by town_code
), sign_centers as (
    select town_name, block_number,
           ST_Centroid(ST_ConvexHull(ST_Collect(list(ST_Point(easting, northing))))) as point
    from signs
    group by town_name, block_number
), sign_distances as (
    select f.town_code, f.source_block_number, f.hull,
           n.candidate_town_names, s.town_name, s.block_number,
           ST_Distance(f.hull, s.point) as distance_m
    from frontage f
    join town_names n using (town_code)
    join sign_centers s on list_contains(n.candidate_town_names, s.town_name)
), nearest_sign as (
    select *, lead(distance_m) over by_distance as next_distance_m
    from sign_distances
    window by_distance as (
        partition by town_code, source_block_number
        order by distance_m, town_name, block_number
    )
    qualify row_number() over by_distance = 1
        and distance_m <= 5
        and (next_distance_m is null or next_distance_m - distance_m > 3)
), source as (
    select min(catalog_date) as source_date
    from {{ ref('source_file') }}
    having count(distinct catalog_date) = 1 and count(catalog_date) = count(*)
)
select
    '131148' as local_government_code,
    s.town_name,
    s.block_number::varchar as block_number,
    p.residence_number::varchar as residence_number,
    p.residence_suffix::varchar as residence_branch_number,
    p.longitude,
    p.latitude,
    s.town_code::varchar || ':' || s.source_block_number::varchar as source_block_id,
    ST_AsText(s.hull) as frontage_hull_wkt,
    'EPSG:6677' as frontage_hull_crs,
    s.candidate_town_names,
    'https://www2.wagmap.jp/nakanodatamap/OpenData?mids=67' as source_url,
    'CC-BY-4.0' as license,
    'https://creativecommons.org/licenses/by/4.0/' as license_url,
    source.source_date
from {{ ref('address_point') }} p
join nearest_sign s using (town_code, source_block_number)
cross join source
where s.block_number = s.source_block_number
