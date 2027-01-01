{# 町丁別の世帯数と人口の行が、時点と原典の行の順番（row_order）で一意であること。
   あわせて、時点・区・行の区分・町丁目の名前でも一意であること。 #}

select 'row_order' as key, as_of_date, row_order::varchar as value, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select 'name', as_of_date, city_code || row_type || coalesce(street_address, ''), count(*)
from {{ ref('stats_town_population') }}
group by as_of_date, city_code, row_type, street_address
having count(*) > 1
