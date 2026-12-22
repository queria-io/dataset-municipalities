{# 年齢別人口の行が、時点・原典の行の順番（row_order）・年齢階級で一意であること。
   あわせて、時点・区・行の区分・町丁目の名前・年齢階級でも一意であること。 #}

select 'row_order' as key, as_of_date, row_order::varchar as value, age_group, count(*) as n
from {{ ref('town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select 'name', as_of_date, city_code || row_type || coalesce(street_address, ''), age_group, count(*)
from {{ ref('town_population_by_age') }}
group by as_of_date, city_code, row_type, street_address, age_group
having count(*) > 1
