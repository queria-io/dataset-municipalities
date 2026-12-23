{# 町丁別の世帯数と人口で、合計の行が下の行の和と一致すること（世帯数・人口・男・女のそれぞれ。差は 0）。
   - 地区の行は、その直後に続く町丁の行の和。市の行は、町丁の行の和（地区の和も同じ値になる）
   - 市の行の無い時点のうち、2025-01-01 は町丁の和が川越市の「人口の推移」の 2025 年 1 月の市の値と、
     2026-01-01 は原典の「地域・年齢別人口」の町の和（性別不詳を含まない）と一致する #}

with ordered as (
    select
        *,
        max(case when row_type = '地区' then row_order end)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district_order
    from {{ ref('stats_town_population') }}
),

long as (
    select as_of_date, row_type, row_order, district_order, unnest(['household', 'total', 'male', 'female']) as item,
        unnest([household_total, population_total, population_male, population_female]) as value
    from ordered
),

parents as (
    select as_of_date, row_order as district_order, item, value from long where row_type = '地区'
),

children as (
    select as_of_date, district_order, item, sum(value) as value
    from long where row_type = '町丁'
    group by as_of_date, district_order, item
),

city as (
    select as_of_date, item, value from long where row_type = '市'

    union all

    select d, item, value
    from (values
        (date '2025-01-01', 'household', 169532),
        (date '2025-01-01', 'total', 352805),
        (date '2025-01-01', 'male', 175530),
        (date '2025-01-01', 'female', 177275),
        (date '2026-01-01', 'household', 171542),
        (date '2026-01-01', 'total', 352606),
        (date '2026-01-01', 'male', 175214),
        (date '2026-01-01', 'female', 177392)
    ) as v(d, item, value)
),

city_children as (
    select as_of_date, item, sum(value) as value
    from long where row_type = '町丁'
    group by as_of_date, item
)

select p.as_of_date, 'district' as level, p.district_order, p.item, p.value as parent, c.value as children
from parents as p
full outer join children as c
    on c.as_of_date = p.as_of_date and c.district_order = p.district_order and c.item = p.item
where (p.value is distinct from c.value)
    -- 地区の行の無い時点の町丁は比べない
    and coalesce(p.district_order, c.district_order) is not null

union all

select p.as_of_date, 'city', null, p.item, p.value, c.value
from city as p
left join city_children as c on c.as_of_date = p.as_of_date and c.item = p.item
where p.value is distinct from c.value
    and p.as_of_date in (select as_of_date from long)
