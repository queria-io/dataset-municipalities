{# 町丁の行の和が全市の行と一致すること（人口・男・女）。世帯数は全市の行だけにある。 #}

with sums as (
    select
        as_of_date,
        sum(population_total) as total,
        sum(population_male) as male,
        sum(population_female) as female
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
    group by as_of_date
)

select c.as_of_date
from {{ ref('stats_town_population') }} as c
left join sums as s using (as_of_date)
where c.row_type = '市' and (
    c.population_total is distinct from s.total
    or c.population_male is distinct from s.male
    or c.population_female is distinct from s.female
)
