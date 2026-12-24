{# 町丁別の年齢別人口で、どの行にも人口・男・女があり、男 + 女が人口（男女計）と一致すること。 #}

select as_of_date, row_order, row_type, street_address, age_group, population_total, population_male, population_female
from {{ ref('stats_town_population_by_age') }}
where population_total is null
    or population_male + population_female is distinct from population_total
