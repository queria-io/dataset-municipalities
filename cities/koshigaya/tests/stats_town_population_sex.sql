{# 町丁別の世帯数と人口で、値がすべてあり、男 + 女が人口と一致すること。 #}

select as_of_date, row_order, row_type, street_address, household_total, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where household_total is null
    or population_total is null
    or population_male is null
    or population_female is null
    or population_male + population_female <> population_total
