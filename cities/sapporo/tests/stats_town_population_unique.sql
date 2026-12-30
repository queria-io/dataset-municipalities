{# 町名・条丁目別の世帯数と人口の行が、時点と原典の行の順番（row_order）で一意であること。
   あわせて、町丁目・町の小計・区の小計の行が、時点・区・区分・名前でも一意であること。 #}

select as_of_date, row_order, null as city_code, null as row_type, null as street_address, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select as_of_date, null, city_code, row_type, street_address, count(*)
from {{ ref('stats_town_population') }}
where row_type in ('町丁目', '町小計', '区小計')
group by as_of_date, city_code, row_type, street_address
having count(*) > 1
