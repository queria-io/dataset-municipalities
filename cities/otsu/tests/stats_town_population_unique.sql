{# 町丁別の世帯数と人口の行が、時点・行の順番（row_order）で一意であり、時点・行の区分・名前でも一意であること。
   行の区分は 市・学区・町丁 の 3 種類で、行の順番は 1 から欠けずに続くこと。 #}

select as_of_date, cast(row_order as varchar) as key_, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select as_of_date, row_type || ' ' || coalesce(street_address, ''), count(*)
from {{ ref('stats_town_population') }}
group by as_of_date, row_type, street_address
having count(*) > 1

union all

select as_of_date, 'row_order', count(*)
from {{ ref('stats_town_population') }}
group by as_of_date
having min(row_order) <> 1 or max(row_order) <> count(*)

union all

select as_of_date, row_type, row_order
from {{ ref('stats_town_population') }}
where row_type not in ('市', '学区', '町丁')
    or (row_type = '市') <> (street_address is null)
    or (row_type = '市') <> (row_order = 1)
