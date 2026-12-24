{# 町丁別の世帯数と人口の行が、時点と原典の行の順番（row_order）で一意であり、
   時点・行の区分・地区・町丁の名前でも一意であること。
   原典に同じ地区の同じ名前の行が 2 つあるのは、市橋地区の「西荘1丁目」と、
   2013-10-01 の芥見東地区の「北山2丁目」「北山3丁目」「大洞3丁目」だけ。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
),

-- 全市と地区の行は、地区を区別しない
keyed as (
    select as_of_date, row_type, case when row_type = '町丁' then district else '' end as district, street_address
    from ordered
)

select as_of_date, row_order, null as street_address, count(*) as n
from ordered
group by as_of_date, row_order
having count(*) > 1

union all

select
    as_of_date,
    null as row_order,
    row_type || '/' || district || '/' || coalesce(street_address, '') as street_address,
    count(*) as n
from keyed
group by as_of_date, row_type, district, street_address
having count(*) > case
    when district = '市橋' and street_address = '西荘1丁目' then 2
    when district = '芥見東' and street_address in ('北山2丁目', '北山3丁目', '大洞3丁目') and as_of_date = date '2013-10-01' then 2
    else 1
end
