{# 町丁別の世帯数と人口が、各年の 1 月 1 日に最も近い時点（1990 年から。183 日以内）と最新の時点にあり、
   どの時点も 市の合計の行が 1 行、区の合計の行が 5 区（青葉区 04101 から泉区 04105）、町丁目の行が 5 区そろっていること。
   時点は pipelines/town_population.py の _select_points と同じ規則で選ぶ。
   時点の Excel の取り違えや、シートの読み落としで区や時点が減ると落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as city_rows,
        count(*) filter (where row_type = '区') as ward_rows,
        count(distinct city_code) filter (where row_type = '区') as ward_codes,
        count(distinct city_code) filter (where row_type = '町丁目') as town_wards
    from {{ ref('town_population') }}
    group by as_of_date
),

januaries as (
    select unnest(generate_series(date '1990-01-01', date_trunc('year', (select max(as_of_date) from by_date)) + interval 1 year, interval 1 year))::date as january
),

nearest as (
    select j.january, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', j.january, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from januaries as j
)

select january as as_of_date, null as ward_rows
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date, ward_rows
from by_date
where city_rows <> 1 or ward_rows <> 5 or ward_codes <> 5 or town_wards <> 5

union all

select b.as_of_date, null
from by_date as b
where b.as_of_date <> (select max(as_of_date) from by_date)
    and not exists (
        select 1 from nearest as n
        where n.as_of_date = b.as_of_date
    )
