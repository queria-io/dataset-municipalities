{# 町丁別の年齢別人口で、値がすべてあり、男 + 女が人口と一致すること。行の区分は町丁だけ。 #}

select as_of_date, row_order, row_type, street_address, age_group, population_total, population_male, population_female
from {{ ref('stats_town_population_by_age') }}
where row_type <> '町丁'
    or street_address is null
    or population_total is null
    or population_male is null
    or population_female is null
    or population_male + population_female <> population_total
