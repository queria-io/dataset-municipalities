{# 町丁別の世帯数と人口の行が、時点と行の順番（row_order。1 から欠けずに続く）で一意であり、時点と町丁の名前でも一意であること。
   原典に同じ名前の行が 2 つある京町と観音町3丁目は、2 行まで。 #}

select as_of_date, cast(row_order as varchar) as key_, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select as_of_date, 'row_order', count(*)
from {{ ref('stats_town_population') }}
group by as_of_date
having min(row_order) <> 1 or max(row_order) <> count(*)

union all

select as_of_date, street_address, count(*)
from {{ ref('stats_town_population') }}
group by as_of_date, street_address
having count(*) > case when street_address in ('京町', '観音町3丁目') then 2 else 1 end
