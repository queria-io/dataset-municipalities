{# 福岡市の公称町別・5歳階級別の人口の行が、時点・区・町丁の名前・年齢階級で一意であり、
   時点と row_order（町丁の順番）と年齢階級でも一意であること。 #}

select 'name' as key, as_of_date, city_code || street_address || age_group as value, count(*) as n
from {{ ref('town_population_by_age') }}
group by as_of_date, city_code, street_address, age_group
having count(*) > 1

union all

select 'row_order', as_of_date, row_order::varchar || age_group, count(*)
from {{ ref('town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1
