{# 町丁別の年齢別人口の行が、時点・行の順番（row_order）・年齢階級で一意であり、同じ行の順番は 1 つの名前であること。
   時点・名前・年齢階級でも一意であること（原典に同じ名前の行が 2 つある京町と観音町3丁目は、2 行まで）。 #}

select as_of_date, cast(row_order as varchar) as key_, age_group, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, cast(row_order as varchar), null, count(*)
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having count(distinct street_address) <> 1

union all

select as_of_date, street_address, age_group, count(*)
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, street_address, age_group
having count(*) > case when street_address in ('京町', '観音町3丁目') then 2 else 1 end
