-- 23区内 都道の路上工事（東京都建設局）。期間ごとに一番新しい原本の行。
-- 起点・終点の座標は住所を ABR で照合したもの（丁目・町字の代表点まで）
select
    w.period,
    w.line_number,
    w.road_name,
    w.operator_name,
    w.direction,
    w.start_address,
    w.end_address,
    s.geo_lat as start_latitude,
    s.geo_lon as start_longitude,
    s.geo_level as start_geo_level,
    e.geo_lat as end_latitude,
    e.geo_lon as end_longitude,
    e.geo_level as end_geo_level,
    w.lane_restriction,
    w.restricted_lanes,
    w.lanes,
    w.work_type,
    w.purpose,
    w.start_month,
    w.end_month,
    w.start_time_1,
    w.end_time_1,
    w.start_time_2,
    w.end_time_2,
    w.source_url,
    w.source_sha256
from {{ ref('stg_construction_road_works') }} as w
left join {{ ref('stg_geocode') }} as s
    on s.org_code = 't000014' and s.address = w.start_address
left join {{ ref('stg_geocode') }} as e
    on e.org_code = 't000014' and e.address = w.end_address
order by w.period, w.line_number
