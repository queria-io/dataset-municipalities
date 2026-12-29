{# 町丁別の世帯数と人口で、人口が男と女の和と一致すること（3 つとも値がある行）。秘匿された町丁目は 3 つとも NULL。 #}

select as_of_date, row_order, row_type, street_address, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where population_total is distinct from population_male + population_female
    and (population_total is not null or population_male is not null or population_female is not null)
