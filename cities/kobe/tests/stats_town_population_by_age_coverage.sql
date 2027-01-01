{# 年齢階級別人口が、町丁目別の世帯数と人口（town_population）と同じ時点にそろい、どの時点も 9 区（東灘区 28101 から西区 28111）の
   町丁目の行があること。時点の取り違えや、Excel の読み落としで年や区が減ると落ちる。 #}

with by_age as (
    select as_of_date, count(distinct city_code) filter (where row_type = '町丁目') as wards
    from {{ ref('town_population_by_age') }}
    group by as_of_date
),

by_town as (
    select distinct as_of_date from {{ ref('stats_town_population') }}
)

select t.as_of_date, a.wards
from by_town as t
left join by_age as a on a.as_of_date = t.as_of_date
where a.as_of_date is null or a.wards <> 9

union all

select a.as_of_date, a.wards
from by_age as a
left join by_town as t on t.as_of_date = a.as_of_date
where t.as_of_date is null
