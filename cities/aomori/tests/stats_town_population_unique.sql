{# 町丁別の世帯数と人口の行が、時点・行の順番（row_order）と、時点・名前で一意であること。
   行の区分は町丁だけで、行の順番は 1 から欠けずに続くこと。 #}

select as_of_date, cast(row_order as varchar) as key_, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select as_of_date, street_address, count(*)
from {{ ref('stats_town_population') }}
group by as_of_date, street_address
having count(*) > 1

union all

select as_of_date, 'row_order', count(*)
from {{ ref('stats_town_population') }}
group by as_of_date
having min(row_order) <> 1 or max(row_order) <> count(*)

union all

select as_of_date, row_type, row_order
from {{ ref('stats_town_population') }}
where row_type <> '町丁' or street_address is null
