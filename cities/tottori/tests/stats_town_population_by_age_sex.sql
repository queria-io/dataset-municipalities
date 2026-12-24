{# 町丁別の年齢別人口で、男と女がそろっていて、男 + 女が人口（男女計）と一致すること。
   階級を秘匿した行は 3 つとも NULL であること。 #}

select as_of_date, row_order, row_type, street_address, age_group, population_total, population_male, population_female
from {{ ref('stats_town_population_by_age') }}
where population_male + population_female is distinct from population_total
    or (population_total is null) <> (population_male is null)
    or (population_total is null) <> (population_female is null)
