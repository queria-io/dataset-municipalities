{# エレベーター点検・工事日程のステージング。点検日は「2026/12/04」で、更新工事で長く使えないときは空。
   時刻は「10:00」のほか「終車」「始発」があるので文字列のまま。
   項目定義書の例は緯度と経度が逆なので、緯度が 90 を超える行は入れ替える。 #}

select
    period,
    cast(line_number as integer) as line_number,
    railway_id,
    railway_code,
    railway_name,
    railway_name_en,
    station_id,
    station_code,
    try_cast(nullif(station_order, '') as integer) as station_order,
    station_name,
    station_name_en,
    elevator_id,
    nullif(floors, '') as floors,
    nullif(location, '') as location,
    case when try_cast(latitude as double) > 90 then try_cast(longitude as double) else try_cast(nullif(latitude, '') as double) end as latitude,
    case when try_cast(latitude as double) > 90 then try_cast(latitude as double) else try_cast(nullif(longitude, '') as double) end as longitude,
    try_cast(nullif(weight_limit, '') as integer) as weight_limit,
    nullif(time_of_day, '') as time_of_day,
    cast(try_strptime(inspection_date, '%Y/%m/%d') as date) as inspection_date,
    nullif(start_time, '') as start_time,
    nullif(end_time, '') as end_time,
    case upper(barrier_free_route) when 'TRUE' then true when 'FALSE' then false end as barrier_free_route,
    source_url,
    source_sha256
from {{ ref('raw_construction_elevator_inspections') }}
