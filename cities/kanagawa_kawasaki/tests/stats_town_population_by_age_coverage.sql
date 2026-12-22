{# 町丁別の年齢階級別人口が、各年の 1 月 1 日に最も近い時点（1998 年 12 月末から。183 日以内）と最新の時点にあり、
   どの時点も区の合計の行が 7 区そろっていること。
   時点は 12 月末（最新年は最新の時点も）で、pipelines/town_population.py の _select_points が決める。
   時点の Excel の取り違えや、ファイルの読み落としで区や時点が減ると落ちる。 #}

with by_date as (
    select as_of_date, count(distinct city_code) filter (where row_type = '区') as wards
    from {{ ref('town_population_by_age') }}
    group by as_of_date
),

januaries as (
    select unnest(generate_series(date '1999-01-01', date_trunc('year', (select max(as_of_date) from by_date)) + interval 1 year, interval 1 year))::date as january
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
where wards <> 7
