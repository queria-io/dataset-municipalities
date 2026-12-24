{# 町丁別の世帯数と人口の行が、時点と行の順番（row_order）で一意で、順番が 1 から欠けなく並び、
   時点・行の区分・名前でも一意であること。 #}

select as_of_date, null as row_type, null as street_address, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date
having count(*) <> count(distinct row_order) or min(row_order) <> 1 or max(row_order) <> count(*)

union all

select as_of_date, row_type, street_address, count(*)
from {{ ref('stats_town_population') }}
group by as_of_date, row_type, street_address
having count(*) > 1
