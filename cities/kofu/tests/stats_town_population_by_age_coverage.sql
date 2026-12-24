{# 町丁別の年齢別人口が、2015 年から最新の時点まで毎年の 3 月末にあり、
   どの時点も市の行が 1 行、町丁の行が 200 行以上あること。年のファイルの読み落としや取り違えで落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as cities,
        count(*) filter (where row_type = '町丁') as towns
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
    group by as_of_date
),

expected as (
    select make_date(year, 3, 31) as as_of_date
    from range(2015, (select year(max(as_of_date)) + 1 from by_date)) as r(year)
)

select e.as_of_date, null as cities, null as towns
from expected as e
where e.as_of_date not in (select as_of_date from by_date)

union all

select as_of_date, cities, towns
from by_date
where as_of_date not in (select as_of_date from expected)
    or cities <> 1
    or towns < 200

union all

select d as as_of_date, null, null
from (values (date '2016-03-31'), (date '2021-03-31')) as v(d)
where d not in (select as_of_date from by_date)
