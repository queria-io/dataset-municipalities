{# 町丁別の世帯数と人口で、町丁の行の和が支所の行と、支所の行の和が市の行と一致すること（世帯数・人口・男・女）。
   支所の町丁の行は、支所の行の次から、次の支所の行の前まで。町丁の読み落としや重複、値の読み違いで落ちる。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '支所' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as branch
    from {{ ref('stats_town_population') }}
),

children as (
    select
        as_of_date, '支所' as level, branch,
        sum(household_total) as households, sum(population_total) as total,
        sum(population_male) as male, sum(population_female) as female
    from ordered
    where row_type = '町丁'
    group by as_of_date, branch

    union all

    select
        as_of_date, '市', null,
        sum(household_total), sum(population_total), sum(population_male), sum(population_female)
    from ordered
    where row_type = '支所'
    group by as_of_date
),

parents as (
    select
        as_of_date, row_type as level, case when row_type = '支所' then street_address end as branch,
        household_total as households, population_total as total, population_male as male, population_female as female
    from ordered
    where row_type in ('市', '支所')
)

select
    coalesce(p.as_of_date, c.as_of_date) as as_of_date,
    coalesce(p.level, c.level) as level,
    coalesce(p.branch, c.branch) as branch,
    p.total,
    c.total as children_total
from parents as p
full join children as c
    on c.as_of_date = p.as_of_date and c.level = p.level and c.branch is not distinct from p.branch
where p.households is distinct from c.households
    or p.total is distinct from c.total
    or p.male is distinct from c.male
    or p.female is distinct from c.female
