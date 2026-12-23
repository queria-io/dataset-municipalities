{# 男 + 女が男女計と一致し、値が欠けていないこと。 #}

select *
from {{ ref('stats_town_population_by_age') }}
where population_total is null or population_male is null or population_female is null
    or population_male + population_female <> population_total
    or population_male < 0 or population_female < 0
