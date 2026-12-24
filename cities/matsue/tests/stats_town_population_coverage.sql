{# 町丁別の世帯数と人口が、各年の 1 月 1 日に最も近い時点（2007 年から。183 日以内）と最新の時点にあり、
   どの時点も市の行が 1 行、地域の行が 2011 年 8 月の東出雲町の編入の前は 9 行、後は 10 行そろっていること。
   時点のファイルの取り違えや、行の読み落としで地域や時点が減ると落ちる。
   1 月 1 日に最も近い時点でも最新の時点でもない時点が混ざっても落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as cities,
        count(*) filter (where row_type = '地域') as areas
    from {{ ref('stats_town_population') }}
    group by as_of_date
),

januaries as (
    select unnest(generate_series(date '2007-01-01', (select max(as_of_date) from by_date) + interval 183 day, interval 1 year))::date as january
),

nearest as (
    select j.january, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', j.january, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from januaries as j
)

select january as as_of_date, null as cities, null as areas
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date, cities, areas
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, cities, areas
from by_date
where cities <> 1 or areas <> case when as_of_date < date '2011-08-01' then 9 else 10 end

union all

select d as as_of_date, null, null
from (values (date '2015-12-31'), (date '2020-12-31')) as v(d)
where d not in (select as_of_date from by_date)
