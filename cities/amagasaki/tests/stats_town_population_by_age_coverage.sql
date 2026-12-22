{# 町丁別の年齢別人口が、各年の 1 月 1 日に最も近い時点（2013 年 3 月末から。183 日以内）と最新の時点にあり、
   どの時点も全市の合計の行が 1 行、地区の合計の行が 6 行、町丁の行があり、6 つの地区すべてに町丁の行があること。
   時点は毎年 3 月末（pipelines/town_population.py の _select_points）。
   確かめる 1 月 1 日は、最初の時点の 183 日前から最新の時点の 183 日後までの 1 月 1 日。
   時点のファイルの取り違えや、シートの読み落としで地区や時点が減ると落ちる。
   1 月 1 日に最も近い時点でも最新の時点でもない時点が混ざっても落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as city_rows,
        count(*) filter (where row_type = '地区') as district_rows,
        count(*) filter (where row_type = '町丁') as towns
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
    group by as_of_date
),

bounds as (
    select min(as_of_date) as first_date, max(as_of_date) as last_date from by_date
),

januaries as (
    select january
    from (
        select unnest(generate_series(date_trunc('year', first_date) - interval 1 year, (select max(as_of_date) from by_date) + interval 183 day, interval 1 year))::date as january
        from bounds
    )
    cross join bounds
    where january >= first_date - interval 183 day
        and january <= (select max(as_of_date) from by_date) + interval 183 day
),

nearest as (
    select j.january, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', j.january, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from januaries as j
),

by_district as (
    select
        as_of_date,
        count(*) filter (where row_type = '町丁') as towns
    from (
        select
            *,
            count(*) filter (where row_type = '地区') over (partition by as_of_date order by row_order) as district_order
        from {{ ref('town_population_by_age') }}
        where age_group = '総数' and row_type <> '市'
    )
    group by as_of_date, district_order
)

select january as as_of_date, null as city_rows, null as district_rows, null as towns
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date, city_rows, district_rows, towns
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, city_rows, district_rows, towns
from by_date
where city_rows <> 1 or district_rows <> 6 or towns = 0

union all

select as_of_date, null, null, towns
from by_district
where towns = 0
