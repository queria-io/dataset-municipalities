{# 路上工事のステージング。原典の全角の数字・斜線を半角にしてから型を付ける。
   年は 4 桁のほかに「26」のような下 2 桁があり、2000 年代として読む。
   車線は「1車線／4車線」が制限する車線数／今の車線数、「規制なし」は制限 0。
   時刻は 22:00〜6:00 のように日をまたぐことがある。 #}

with normalized as (
    select
        * replace (
            translate(lane_restriction, '０１２３４５６７８９／', '0123456789/') as lane_restriction,
            translate(start_year, '０１２３４５６７８９', '0123456789') as start_year,
            translate(start_month, '０１２３４５６７８９', '0123456789') as start_month,
            translate(end_year, '０１２３４５６７８９', '0123456789') as end_year,
            translate(end_month, '０１２３４５６７８９', '0123456789') as end_month
        )
    from {{ ref('raw_construction_road_works') }}
),

typed as (
    select
        *,
        try_cast(nullif(start_year, '') as integer) as start_year_number,
        try_cast(nullif(end_year, '') as integer) as end_year_number,
        regexp_extract(lane_restriction, '^(\d+)車線/(\d+)車線$', ['restricted', 'total']) as lanes
    from normalized
)

select
    period,
    cast(line_number as integer) as line_number,
    nullif(road_name, '') as road_name,
    nullif(operator_name, '') as operator_name,
    nullif(direction, '') as direction,
    nullif(start_address, '') as start_address,
    nullif(end_address, '') as end_address,
    nullif(lane_restriction, '') as lane_restriction,
    case
        when lane_restriction = '規制なし' then 0
        else try_cast(nullif(lanes.restricted, '') as integer)
    end as restricted_lanes,
    try_cast(nullif(lanes.total, '') as integer) as lanes,
    nullif(work_type, '') as work_type,
    nullif(purpose, '') as purpose,
    try_cast(make_date(
        case when start_year_number < 100 then start_year_number + 2000 else start_year_number end,
        try_cast(nullif(start_month, '') as integer),
        1
    ) as date) as start_month,
    try_cast(make_date(
        case when end_year_number < 100 then end_year_number + 2000 else end_year_number end,
        try_cast(nullif(end_month, '') as integer),
        1
    ) as date) as end_month,
    cast(try_strptime(nullif(start_time_1, ''), '%H:%M') as time) as start_time_1,
    cast(try_strptime(nullif(end_time_1, ''), '%H:%M') as time) as end_time_1,
    cast(try_strptime(nullif(start_time_2, ''), '%H:%M') as time) as start_time_2,
    cast(try_strptime(nullif(end_time_2, ''), '%H:%M') as time) as end_time_2,
    source_url,
    source_sha256
from typed
