{# 町丁別の年齢別人口で、町丁の行の和が支所の行と、支所の行の和が市の行と、年齢階級ごとに一致すること（人口・男・女）。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '支所' then street_address end ignore nulls)
            over (partition by as_of_date, age_group order by row_order rows between unbounded preceding and current row) as branch
    from {{ ref('stats_town_population_by_age') }}
),

children as (
    select
        as_of_date, age_group, '支所' as level, branch,
        sum(population_total) as total, sum(population_male) as male, sum(population_female) as female
    from ordered
    where row_type = '町丁'
    group by as_of_date, age_group, branch

    union all

    select as_of_date, age_group, '市', null, sum(population_total), sum(population_male), sum(population_female)
    from ordered
    where row_type = '支所'
    group by as_of_date, age_group
),

parents as (
    select
        as_of_date, age_group, row_type as level, case when row_type = '支所' then street_address end as branch,
        population_total as total, population_male as male, population_female as female
    from ordered
    where row_type in ('市', '支所')
)

select
    coalesce(p.as_of_date, c.as_of_date) as as_of_date,
    coalesce(p.age_group, c.age_group) as age_group,
    coalesce(p.branch, c.branch) as branch,
    p.total,
    c.total as children_total
from parents as p
full join children as c
    on c.as_of_date = p.as_of_date and c.age_group = p.age_group and c.level = p.level
    and c.branch is not distinct from p.branch
where p.total is distinct from c.total
    or p.male is distinct from c.male
    or p.female is distinct from c.female
