{# 町丁目別の年齢別人口が、各年の 1 月 1 日に最も近い時点（2003 年 3 月末から。183 日以内）と最新の時点にあり、
   どの時点も 8 区の町丁目の行がそろっていること。
   時点は 2003 年が 3 月末と 12 月末、以降は 12 月末（pipelines/town_population.py の _select_points）。
   時点のファイルの取り違えや、シートの読み落としで区や時点が減ると落ちる。
   1 月 1 日に最も近い時点でも最新の時点でもない時点が混ざっても落ちる。 #}

with by_date as (
    select as_of_date, count(distinct city_code) as wards
    from {{ ref('town_population_by_age') }}
    group by as_of_date
),

januaries as (
    select unnest(generate_series(date '2003-01-01', date_trunc('year', (select max(as_of_date) from by_date)) + interval 1 year, interval 1 year))::date as january
),

nearest as (
    select j.january, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', j.january, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from januaries as j
)

select january as as_of_date, null as wards
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date, wards
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, wards
from by_date
where wards <> 8
