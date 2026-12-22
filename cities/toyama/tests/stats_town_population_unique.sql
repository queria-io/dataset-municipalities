{# 町丁別の世帯数と人口の行が、時点と原典の行の順番（row_order）で一意であり、
   時点・行の区分・地域・地区・町丁の名前でも一意であること。同じ名前の町丁が別の地区にあるのは別の行。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地域' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as region,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
)

select as_of_date, row_order, null as street_address, count(*) as n
from ordered
group by as_of_date, row_order
having count(*) > 1

union all

select
    as_of_date,
    null as row_order,
    row_type || '/' || coalesce(case when row_type <> '市' then region end, '') || '/'
        || coalesce(case when row_type in ('地区', '町丁') then district end, '') || '/' || coalesce(street_address, '') as street_address,
    count(*) as n
from ordered
group by as_of_date, row_type, case when row_type <> '市' then region end, case when row_type in ('地区', '町丁') then district end, street_address
having count(*) > 1
