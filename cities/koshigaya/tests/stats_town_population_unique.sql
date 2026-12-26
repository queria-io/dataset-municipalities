{# 町丁別の世帯数と人口の行が、時点と行の順番（row_order）で一意であり、時点・地区・町丁の名前でも一意であること。
   町丁の名前は時点ごとに一意であること。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
)

select as_of_date, row_order, null as name, count(*) as n
from ordered
group by as_of_date, row_order
having count(*) > 1

union all

select as_of_date, null, row_type || '/' || coalesce(district, '') || '/' || coalesce(street_address, ''), count(*)
from ordered
group by as_of_date, row_type, district, street_address
having count(*) > 1

union all

select as_of_date, null, street_address, count(*)
from ordered
where row_type = '町丁'
group by as_of_date, street_address
having count(*) > 1
