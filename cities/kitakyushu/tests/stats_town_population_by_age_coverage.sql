{# 町丁別の年齢別人口が、各年の 1 月 1 日に最も近い時点（1989 年 9 月末から。183 日以内）と最新の時点にあり、
   どの時点も 7 区の町丁の行がそろい、区の合計の行が、原典にある時点（1989 年 9 月末と 1990 年 9 月末を除く）で 7 行あること。
   時点は 1999 年までが 9 月末、2000 年からが 3 月末、最新の時点が 2026 年 9 月末（pipelines/town_population.py の _select_points）。
   確かめる 1 月 1 日は、最初の時点の 183 日前から最新の時点の 183 日後までの 1 月 1 日。
   時点のファイルの取り違えや、シートの読み落としで区や時点が減ると落ちる。
   1 月 1 日に最も近い時点でも最新の時点でもない時点が混ざっても落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(distinct city_code) filter (where row_type = '町丁') as wards,
        count(distinct city_code) filter (where row_type = '区') as ward_rows
    from {{ ref('town_population_by_age') }}
    group by as_of_date
),

bounds as (
    select min(as_of_date) as first_date, max(as_of_date) as last_date from by_date
),

januaries as (
    select january
    from (
        select unnest(generate_series(date_trunc('year', first_date) - interval 1 year, last_date + interval 183 day, interval 1 year))::date as january
        from bounds
    )
    cross join bounds
    where january >= first_date - interval 183 day
        and january <= last_date + interval 183 day
),

nearest as (
    select j.january, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', j.january, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from januaries as j
)

select january as as_of_date, null as wards, null as ward_rows
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date, wards, ward_rows
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, wards, ward_rows
from by_date
where wards <> 7
    or ward_rows <> case when as_of_date in (date '1989-09-30', date '1990-09-30') then 0 else 7 end
