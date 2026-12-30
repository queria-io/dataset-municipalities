{# 町丁別の世帯数と人口が、時点・原典の行の順番（row_order）で一意であり、
   市・区・町丁目・字の行が、時点・区・行の区分・名前で一意であること（名前が同じ町丁目の行は原典に無い）。 #}

select as_of_date, row_order, null as street_address, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select as_of_date, null, concat(city_code, ' ', row_type, ' ', coalesce(street_address, '')), count(*)
from {{ ref('stats_town_population') }}
group by as_of_date, city_code, row_type, street_address
having count(*) > 1
