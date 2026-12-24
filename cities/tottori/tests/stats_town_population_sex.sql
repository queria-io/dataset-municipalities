{# 町丁別の世帯数と人口で、どの行にも世帯数・人口・男・女があり、男 + 女が人口と一致すること。
   列の取り違えや、行の読み違えがあると落ちる。 #}

select as_of_date, row_order, row_type, street_address, household_total, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where household_total is null
    or population_total is null
    or population_male + population_female is distinct from population_total
