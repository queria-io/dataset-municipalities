{# 町丁別の年齢別人口で、男女別の値が 2013 年からの時点にはすべてあり、2012 年の時点にはすべて無いこと
   （2012 年の原典の年齢の列は男女計だけ）。男 + 女が人口（男女計）と一致すること。 #}

select as_of_date, row_order, row_type, street_address, age_group, population_total, population_male, population_female
from {{ ref('stats_town_population_by_age') }}
where population_total is null
    or (
        as_of_date >= date '2013-01-01'
        and population_male + population_female is distinct from population_total
    )
    or (
        as_of_date < date '2013-01-01'
        and (population_male is not null or population_female is not null)
    )
