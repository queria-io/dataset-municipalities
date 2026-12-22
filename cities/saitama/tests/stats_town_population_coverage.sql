{# 町丁別の世帯数と人口が、2013 年から最新の年まで毎年 1 月 1 日の時点にそろい、
   そのほかは最新の時点の 1 つだけであること。どの時点も 10 区（西区 11101 から岩槻区 11110）の町丁の行があること。
   時点の取り違えや、CSV の読み落としで年や区が減ると落ちる。 #}

with by_date as (
    select as_of_date, count(distinct city_code) as wards, min(city_code) as first_code, max(city_code) as last_code
    from {{ ref('town_population') }}
    group by as_of_date
),

latest as (
    select max(as_of_date) as as_of_date from by_date
),

expected as (
    select make_date(y.year, 1, 1) as as_of_date
    from range(2013, (select year(as_of_date) from latest) + 1) as y(year)
    union
    select as_of_date from latest
)

select e.as_of_date, b.as_of_date as found, b.wards
from expected as e
left join by_date as b on b.as_of_date = e.as_of_date
where b.as_of_date is null
    or b.wards <> 10
    or b.first_code <> '11101'
    or b.last_code <> '11110'

union all

select null, b.as_of_date, b.wards
from by_date as b
left join expected as e on e.as_of_date = b.as_of_date
where e.as_of_date is null
