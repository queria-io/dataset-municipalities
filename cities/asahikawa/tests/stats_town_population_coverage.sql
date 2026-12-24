{# 町丁別の世帯数と人口が、各年の 1 月 1 日（2016 年から）と最新の時点にあること。
   最新の時点には照合する総数が無いので、町丁の行の数と、前の時点からの全市の人口の変化も見る。
   次で落ちる: 1 月 1 日が無い。1 月 1 日でも最新でもない時点が混ざる。町丁の行が 2,000 行を下回る。
   全市の人口が前の時点から 2% を超えて変わる。 #}

with by_date as (
    select as_of_date, count(*) as towns, sum(population_total) as population
    from {{ ref('stats_town_population') }}
    group by as_of_date
),

januaries as (
    select unnest(generate_series(date '2016-01-01', (select max(as_of_date) from by_date), interval 1 year))::date as as_of_date
),

changes as (
    select as_of_date, towns, population, lag(population) over (order by as_of_date) as previous
    from by_date
)

select as_of_date, null as towns, '1 月 1 日の時点が無い' as problem
from januaries
where as_of_date not in (select as_of_date from by_date)

union all

select as_of_date, towns, '想定にない時点' as problem
from by_date
where as_of_date not in (select as_of_date from januaries)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, towns, '町丁の行が少ない' as problem
from by_date
where towns < 2000

union all

select as_of_date, towns, '全市の人口の変化が大きい' as problem
from changes
where abs(population - previous) > previous * 0.02
