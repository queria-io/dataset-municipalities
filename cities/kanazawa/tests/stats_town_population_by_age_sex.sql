{# 町丁別の年齢別人口で、人口・男・女はそろってあるかそろって NULL で、男 + 女が人口（男女計）と一致し、行の区分が町丁だけであること。 #}

select as_of_date, row_order, row_type, street_address, age_group, population_total, population_male, population_female
from {{ ref('stats_town_population_by_age') }}
where row_type <> '町丁'
    or (population_total is null)::int + (population_male is null)::int + (population_female is null)::int not in (0, 3)
    or population_male + population_female <> population_total
