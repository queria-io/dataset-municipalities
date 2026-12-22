{# 町丁別の年齢別人口が、各年の 3 月 31 日に最も近い時点（2005 年から。183 日以内）と最新の時点にあり、
   どの時点も市の行が 1 行、地域の行が 7 行そろっていること。
   時点は、各年の 3 月末と最新の時点（pipelines/town_population.py の _select_points）。
   時点のファイルの取り違えや、シートの読み落としで地域や時点が減ると落ちる。
   3 月 31 日に最も近い時点でも最新の時点でもない時点が混ざっても落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as cities,
        count(*) filter (where row_type = '地域') as regions
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
    group by as_of_date
),

marches as (
    select unnest(generate_series(date '2005-03-31', (select max(as_of_date) from by_date) + interval 183 day, interval 1 year))::date as march
),

nearest as (
    select m.march, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', m.march, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from marches as m
)

select march as as_of_date, null as cities, null as regions
from nearest
where as_of_date is null or abs(date_diff('day', march, as_of_date)) > 183

union all

select as_of_date, cities, regions
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, cities, regions
from by_date
where cities <> 1 or regions <> 7
