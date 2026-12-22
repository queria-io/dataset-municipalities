{# 町丁別の年齢別人口の行が、時点・原典の行の順番（row_order）・年齢階級で一意であり、
   時点・行の区分・地域・地区・町丁の名前・年齢階級でも一意であること。
   原典の 2005-03-31 は、広田地区に「上冨居新町」のブロックが 2 つあり（片方は秘匿）、どちらも取り込んでいるので、この 1 件だけは 2 行を許す。 #}

with blocks as (
    select distinct as_of_date, row_order, row_type, street_address
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
),

ordered as (
    select
        *,
        last_value(case when row_type = '地域' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as region,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from blocks
)

select as_of_date, row_order, age_group, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select
    o.as_of_date,
    null as row_order,
    o.row_type || '/' || coalesce(case when o.row_type <> '市' then o.region end, '') || '/'
        || coalesce(case when o.row_type in ('地区', '町丁') then o.district end, '') || '/' || coalesce(o.street_address, '') as age_group,
    count(*) as n
from ordered as o
group by o.as_of_date, o.row_type, case when o.row_type <> '市' then o.region end, case when o.row_type in ('地区', '町丁') then o.district end, o.street_address
having count(*) > (case when o.as_of_date = date '2005-03-31' and o.street_address = '上冨居新町' and max(o.district) = '広田' then 2 else 1 end)
