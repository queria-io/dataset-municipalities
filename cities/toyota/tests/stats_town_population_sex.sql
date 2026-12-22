{# 町丁字別の世帯数と人口で、男 + 女が人口（男女計）と一致すること（どれかが NULL の行は比べない）。
   列の取り違えや、行の読み違えがあると落ちる。 #}

select as_of_date, row_order, row_type, street_address, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where population_total is not null
    and population_male is not null
    and population_female is not null
    and population_male + population_female <> population_total
