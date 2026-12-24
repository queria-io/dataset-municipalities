{# 町丁別の年齢別人口で、男 + 女が人口（男女計）と一致すること。男か女が NULL の行は、男女計も NULL であること。
   総数の行と市の行には NULL が無いこと。 #}

select as_of_date, row_order, row_type, street_address, age_group, population_total, population_male, population_female
from {{ ref('stats_town_population_by_age') }}
where population_total is distinct from population_male + population_female
    or (
        (age_group = '総数' or row_type = '市')
        and (population_total is null or population_male is null or population_female is null)
    )
