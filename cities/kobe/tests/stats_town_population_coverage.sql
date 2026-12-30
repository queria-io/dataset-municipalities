{# 町丁目別の世帯数と人口が、2001年から最新の年まで毎年12月末（最新の年に12月末が無いときは、その年の月末の1時点）にそろい、
   どの時点も 9 区（東灘区 28101 から西区 28111）の町丁目の行があること。区の合計の行は、2009年以降の時点で 9 行、
   市の行は 1 行あり、2008年までは 1 行も無い。時点の取り違えや、Excel の読み落としで年や区が減ると落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(distinct city_code) filter (where row_type = '町丁目') as town_wards,
        count(*) filter (where row_type = '区') as ward_rows,
        count(*) filter (where row_type = '市') as city_rows
    from {{ ref('stats_town_population') }}
    group by as_of_date
),

last_year as (
    select max(year(as_of_date)) as year from by_date
),

expected as (
    select y.year, make_date(y.year, 12, 31) as as_of_date
    from range(2001, (select year from last_year)) as y(year)
    union all
    select year, null from last_year
)

select e.year, e.as_of_date, b.as_of_date as found, b.town_wards, b.ward_rows, b.city_rows
from expected as e
left join by_date as b
    on year(b.as_of_date) = e.year and (e.as_of_date is null or b.as_of_date = e.as_of_date)
where b.as_of_date is null
    or b.town_wards <> 9
    or b.ward_rows <> case when e.year >= 2009 then 9 else 0 end
    or b.city_rows <> case when e.year >= 2009 then 1 else 0 end
    or (e.as_of_date is null and b.as_of_date <> last_day(b.as_of_date))

union all

select null, null, as_of_date, null, null, null
from by_date
where year(as_of_date) < 2001
