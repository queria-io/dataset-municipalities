{# 町丁別の世帯数と人口で、どの行にも世帯数と人口があり、男・女は NULL で、行の区分が町丁だけであること。
   原典に男女別の列は無い。 #}

select as_of_date, row_order, row_type, street_address, household_total, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where row_type <> '町丁'
    or household_total is null
    or population_total is null
    or population_male is not null
    or population_female is not null
