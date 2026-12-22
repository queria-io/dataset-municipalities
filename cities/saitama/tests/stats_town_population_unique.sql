{# 町丁別の世帯数と人口の行が、時点と原典の行の順番（row_order）で一意であり、
   時点・区・町丁の名前でも一意であること。原典には区の合計の行が無く、1 行が 1 つの町丁。 #}

select as_of_date, row_order, null as street_address, count(*) as n
from {{ ref('town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select as_of_date, null as row_order, city_and_county || street_address as street_address, count(*) as n
from {{ ref('town_population') }}
group by as_of_date, city_and_county, street_address
having count(*) > 1
