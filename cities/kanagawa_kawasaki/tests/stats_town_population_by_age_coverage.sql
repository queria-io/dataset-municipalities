{# 町丁別の年齢階級別人口が、1998 年 12 月末から最新の時点まで 3・6・9・12 月末の全時点にあり、
   どの時点も区の合計の行が 7 区そろっていること。
   時点の Excel の取り違えや、ファイルの読み落としで区や時点が減ると落ちる。 #}

with by_date as (
    select as_of_date, count(distinct city_code) filter (where row_type = '区') as wards
    from {{ ref('town_population_by_age') }}
    group by as_of_date
),

expected as (
    select last_day(d)::date as as_of_date
    from (
        select unnest(generate_series(date '1998-12-01', (select max(as_of_date) from by_date), interval 1 month)) as d
    ) as months
    where month(d) in (3, 6, 9, 12)
)

select e.as_of_date, b.wards
from expected as e
left join by_date as b on b.as_of_date = e.as_of_date
where b.wards is null or b.wards <> 7

union all

select b.as_of_date, b.wards
from by_date as b
left join expected as e on e.as_of_date = b.as_of_date
where e.as_of_date is null
