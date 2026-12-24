{# 町丁別の世帯数と人口で、直下の行の和が合計の行と一致すること（世帯数・人口・男・女）。
   町丁の行の和は小地区の行（船穂地区と真備地区は地区の行）と、小地区の行の和は地区の行と、地区の行の和は市の行と一致する。
   町丁の読み落としや重複、値の読み違いで落ちる。 #}

with ordered as (
    select
        *,
        case row_type
            when '地区' then 1
            when '小地区' then max(case when row_type = '地区' then row_order end) over w
            when '町丁' then max(case when row_type in ('地区', '小地区') then row_order end) over w
        end as parent_order
    from {{ ref('stats_town_population') }}
    window w as (partition by as_of_date order by row_order rows between unbounded preceding and current row)
),

children as (
    select
        as_of_date, parent_order,
        sum(household_total) as households, sum(population_total) as total,
        sum(population_male) as male, sum(population_female) as female
    from ordered
    where row_type <> '市'
    group by as_of_date, parent_order
),

parents as (
    select * from ordered
    where row_type <> '町丁'
)

select
    coalesce(p.as_of_date, c.as_of_date) as as_of_date,
    coalesce(p.row_order, c.parent_order) as row_order,
    p.street_address,
    p.population_total,
    c.total as children_total
from parents as p
full join children as c
    on c.as_of_date = p.as_of_date and c.parent_order = p.row_order
where p.household_total is distinct from c.households
    or p.population_total is distinct from c.total
    or p.population_male is distinct from c.male
    or p.population_female is distinct from c.female
