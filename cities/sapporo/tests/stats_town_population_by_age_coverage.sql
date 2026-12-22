{# 年齢別人口が 1998 年から最新の年まで毎年 10 月 1 日にあり、どの時点も区の行が 10 区、市の行が 1 行そろっていること。
   時点の取り違えや、リソースの読み落としで年や区が減ると落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(distinct city_code) filter (where row_type = '区') as wards,
        count(distinct city_code) filter (where row_type = '市') as cities
    from {{ ref('town_population_by_age') }}
    group by as_of_date
),

years as (
    select unnest(range(1998, (select max(year(as_of_date)) from by_date) + 1)) as year
)

select y.year, b.as_of_date, b.wards, b.cities
from years as y
left join by_date as b on b.as_of_date = make_date(y.year, 10, 1)
where b.as_of_date is null or b.wards <> 10 or b.cities <> 1
