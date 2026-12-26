{# 町丁別の世帯数と人口で、男 + 女が人口（男女計）と一致し、行の区分が町丁だけであること。
   秘匿された町丁は 4 つの値がすべて NULL で、一部だけが NULL の行は無いこと。 #}

select as_of_date, row_order, row_type, street_address, household_total, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where row_type <> '町丁'
    or (household_total is null)::int + (population_total is null)::int
        + (population_male is null)::int + (population_female is null)::int not in (0, 4)
    or population_male + population_female <> population_total
