{# 町丁別の世帯数と人口の行が、時点と行の順番（row_order）で一意であり、時点・行の区分・町丁の名前でも一意であること。 #}

select as_of_date, row_order, null as street_address, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select as_of_date, null as row_order, street_address, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_type, street_address
having count(*) > 1
