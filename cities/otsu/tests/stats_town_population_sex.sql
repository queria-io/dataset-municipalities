{# 町丁別の世帯数と人口で、値がそろい、男 + 女が人口と一致すること。
   市と学区の行は全部の値がある。町丁の行は、秘匿（全部 NULL）か、人口・男・女がある。
   町丁の世帯数は、時点の全部の行にあるか、全部の行が NULL。 #}

select as_of_date, row_order, row_type, street_address
from {{ ref('stats_town_population') }}
where (row_type <> '町丁' and (household_total is null or population_total is null))
    or (population_total is null and (household_total is not null or population_male is not null or population_female is not null))
    or (population_total is not null and population_male + population_female is distinct from population_total)

union all

select as_of_date, null, '町丁', 'household_total'
from {{ ref('stats_town_population') }}
where row_type = '町丁' and population_total is not null
group by as_of_date
having count(household_total) not in (0, count(*))
