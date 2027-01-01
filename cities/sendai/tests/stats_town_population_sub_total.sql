{# 町丁別の世帯数と人口で、小字の行（row_type = '字'）の和が、直前の町丁目の行（大字計の行。row_order が小さい中で最も近い町丁目）と
   一致すること（世帯数・人口・男・女のそれぞれ）。行は大字計の行、その小字の行の順に並ぶ。
   小字の行を持つ大字計の行ごとに、全時点で一致していて、例外はない。 #}

with ordered as (
    select
        as_of_date,
        city_code,
        row_order,
        row_type,
        street_address,
        household_total,
        population_total,
        population_male,
        population_female,
        max(row_order) filter (where row_type = '町丁目') over (
            partition by as_of_date, city_code order by row_order rows between unbounded preceding and current row
        ) as parent_order
    from {{ ref('stats_town_population') }}
    where row_type in ('町丁目', '字')
),

sub as (
    select
        as_of_date,
        city_code,
        parent_order,
        count(*) as children,
        sum(household_total) as household_total,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from ordered
    where row_type = '字'
    group by as_of_date, city_code, parent_order
)

select s.as_of_date, s.city_code, p.street_address, s.children
from sub as s
left join ordered as p
    on p.as_of_date = s.as_of_date and p.city_code = s.city_code and p.row_order = s.parent_order
where p.row_order is null
    or s.household_total is distinct from p.household_total
    or s.population_total is distinct from p.population_total
    or s.population_male is distinct from p.population_male
    or s.population_female is distinct from p.population_female
