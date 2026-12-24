{# 行が時点・行の順番、時点・名前で一意で、行の区分は 市・町丁、行の順番は 1 から欠けずに続くこと。 #}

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
where row_type not in ('市', '町丁')
    or (row_type = '市') <> (street_address is null)
    or (row_type = '市') <> (row_order = 1)
