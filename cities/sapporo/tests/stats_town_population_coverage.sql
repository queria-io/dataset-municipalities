{# 町名・条丁目別の世帯数と人口が 1998 年 10 月 1 日から最新の時点まで続き、どの時点も区の合計の行が 10 区、
   市の合計の行が 1 行そろっていること。時点の間隔は、2003 年 7 月 1 日までが 6 か月以内、それ以後が 3 か月
   （原典は 2003 年 7 月まで 4 月と 10 月、それ以後は 1・4・7・10 月の各 1 日）。時点の取り違えや、
   リソースの読み落としで時点や区が減ると落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '区') as wards,
        count(*) filter (where row_type = '市') as cities
    from {{ ref('stats_town_population') }}
    group by as_of_date
),

gaps as (
    select
        as_of_date,
        wards,
        cities,
        date_diff('month', lag(as_of_date) over (order by as_of_date), as_of_date) as months
    from by_date
)

select as_of_date, wards, cities, months
from gaps
where wards <> 10 or cities <> 1 or months > case when as_of_date <= date '2003-07-01' then 6 else 3 end

union all

select min(as_of_date), null, null, null
from by_date
having min(as_of_date) <> date '1998-10-01'
