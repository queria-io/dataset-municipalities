{# 町丁別の世帯数と人口が、各年の 1 月 1 日に最も近い時点（2007 年から。183 日以内）と最新の時点にあること。
   次で落ちる: 時点が欠ける。1 月 1 日に最も近い時点でも最新の時点でもない時点が混ざる。町丁の行が 500 行を下回る。 #}

with by_date as (
    select as_of_date, count(*) as towns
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

select january as as_of_date, null as towns, '時点が無い' as problem
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date, towns, '想定にない時点'
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, towns, '町丁の行が少ない'
from by_date
where towns < 500

union all

select d, null, '時点が無い'
from (values (date '2016-01-01'), (date '2021-01-01')) as v(d)
where d not in (select as_of_date from by_date)
