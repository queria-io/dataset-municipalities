{# 町丁別の年齢別人口で、直下の行の和が合計の行と、年齢階級ごとに一致すること。
   町丁の行の和は小地区の行（船穂地区と真備地区は地区の行）と、小地区の行の和は地区の行と、地区の行の和は市の行と一致する。 #}

with ordered as (
    select
        *,
        case row_type
            when '地区' then 1
            when '小地区' then max(case when row_type = '地区' then row_order end) over w
            when '町丁' then max(case when row_type in ('地区', '小地区') then row_order end) over w
        end as parent_order
    from {{ ref('stats_town_population_by_age') }}
    window w as (partition by as_of_date, age_group order by row_order rows between unbounded preceding and current row)
),

children as (
    select as_of_date, age_group, parent_order, sum(population_total) as total
    from ordered
    where row_type <> '市'
    group by as_of_date, age_group, parent_order
),

parents as (
    select * from ordered
    where row_type <> '町丁'
)

select
    coalesce(p.as_of_date, c.as_of_date) as as_of_date,
    coalesce(p.age_group, c.age_group) as age_group,
    coalesce(p.row_order, c.parent_order) as row_order,
    p.population_total,
    c.total as children_total
from parents as p
full join children as c
    on c.as_of_date = p.as_of_date and c.age_group = p.age_group and c.parent_order = p.row_order
where p.population_total is distinct from c.total
