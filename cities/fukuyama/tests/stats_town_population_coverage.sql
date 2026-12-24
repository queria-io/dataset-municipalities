{# 町丁別の世帯数と人口が、2012 年からの各年の 1 月 1 日に最も近い時点（183 日以内）と最新の時点にあり、
   どの時点も市の行と住居表示未決定分の行が 1 行、町丁の行が 440 行以上あること。
   全市の人口が前の時点から 2% を超えて変わらないこと。
   時点の抜けや、ファイルの読み落とし・取り違えで落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as cities,
        count(*) filter (where row_type = 'その他') as others,
        count(*) filter (where row_type = '町丁') as towns,
        sum(population_total) filter (where row_type = '市') as population
    from {{ ref('stats_town_population') }}
    group by as_of_date
),

januaries as (
    select unnest(generate_series(date '2012-01-01', (select max(as_of_date) from by_date) + interval 183 day, interval 1 year))::date as january
)

select january as as_of_date, 'missing' as problem
from januaries as j
where not exists (select 1 from by_date as b where abs(date_diff('day', j.january, b.as_of_date)) <= 183)

union all

select as_of_date, 'rows'
from by_date
where cities <> 1 or others <> 1 or towns < 440

union all

select as_of_date, 'population'
from (select *, lag(population) over (order by as_of_date) as previous from by_date)
where abs(population - previous) > previous * 0.02

union all

select d, 'required'
from (values (date '2016-03-31'), (date '2021-03-31')) as v(d)
where d not in (select as_of_date from by_date)
