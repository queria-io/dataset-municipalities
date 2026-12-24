{# 町丁別の世帯数と人口で、男 + 女が人口と一致し、どの値も NULL でないこと。 #}

select as_of_date, row_order, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where household_total is null
    or population_total is null
    or population_male is null
    or population_female is null
    or population_male + population_female <> population_total
