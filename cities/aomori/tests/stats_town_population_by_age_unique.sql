{# 町丁別の年齢別人口の行が、時点・行の順番（row_order）・年齢階級と、時点・名前・年齢階級で一意であること。 #}

select as_of_date, cast(row_order as varchar) as key_, age_group, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, street_address, age_group, count(*)
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, street_address, age_group
having count(*) > 1

union all

select as_of_date, row_type, age_group, row_order
from {{ ref('stats_town_population_by_age') }}
where row_type <> '町丁' or street_address is null
