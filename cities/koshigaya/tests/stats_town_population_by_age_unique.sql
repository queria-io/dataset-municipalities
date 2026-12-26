{# 町丁別の年齢別人口の行が、時点・行の順番（row_order）・年齢の区分で一意であり、町丁の名前も時点ごとに一意であること。 #}

select as_of_date, row_order, age_group as name, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, null, street_address, count(*)
from {{ ref('stats_town_population_by_age') }}
where age_group = '総数'
group by as_of_date, street_address
having count(*) > 1
