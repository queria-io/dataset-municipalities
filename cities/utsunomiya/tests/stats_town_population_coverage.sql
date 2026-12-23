{# 町丁別の世帯数と人口が、各年の 1 月 1 日に最も近い時点（2012 年から。183 日以内）と最新の時点にあること。
   時点は pipelines/town_population.py の _select_points で選ぶ。
   時点が減る、1 月 1 日に最も近い時点でも最新の時点でもない時点が混ざる、町丁の行が 400 行を下回ると落ちる。 #}

with by_date as (
    select as_of_date, count(*) filter (where row_type = '町丁') as towns
    from {{ ref('stats_town_population') }}
    group by as_of_date
),

januaries as (
    select unnest(generate_series(date '2012-01-01', (select max(as_of_date) from by_date) + interval 183 day, interval 1 year))::date as january
),

nearest as (
    select j.january, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', j.january, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from januaries as j
)

select january as as_of_date, null as towns
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date, towns
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, towns
from by_date
where towns < 400

union all

-- 2016-03-31 と 2021-03-31 が入っていること
select d as as_of_date, null as towns
from (values (date '2016-03-31'), (date '2021-03-31')) as v(d)
where d not in (select as_of_date from by_date)
