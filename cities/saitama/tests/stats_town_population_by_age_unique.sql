{# 町丁別・各歳別の人口の行が、時点・原典の町丁の順番（row_order）・年齢で一意であり、
   時点・区・町丁の名前・年齢でも一意であること。 #}

select as_of_date, row_order, age_group, count(*) as n
from {{ ref('town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, null as row_order, city_and_county || street_address || age_group as age_group, count(*) as n
from {{ ref('town_population_by_age') }}
group by as_of_date, city_and_county, street_address, age_group
having count(*) > 1
