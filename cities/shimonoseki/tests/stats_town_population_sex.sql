{# どの行にも人口・男・女があり、男 + 女が人口と一致すること。 #}

select as_of_date, row_order, street_address
from {{ ref('stats_town_population') }}
where population_total is null
    or population_male + population_female is distinct from population_total
