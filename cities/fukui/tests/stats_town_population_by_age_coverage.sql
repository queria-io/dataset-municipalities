{# 町丁別の年齢別人口が、各年の 1 月 1 日に最も近い時点（2011 年から。183 日以内）と最新の時点にあること。
   2010 年 1 月 1 日から 183 日以内の時点は原典に無い。1 月 1 日に最も近い時点でも最新の時点でもない時点が
   混ざっても落ちる。 #}

with by_date as (
    select distinct as_of_date from {{ ref('stats_town_population_by_age') }}
),

januaries as (
    select unnest(generate_series(date '2011-01-01', (select max(as_of_date) from by_date) + interval 183 day, interval 1 year))::date as january
),

nearest as (
    select j.january, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', j.january, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from januaries as j
)

select january as as_of_date
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

-- 2015-10-01（2016 年 1 月 1 日に最も近い時点）と 2021-01-01 が入っていること
select d
from (values (date '2015-10-01'), (date '2021-01-01')) as v(d)
where d not in (select as_of_date from by_date)
