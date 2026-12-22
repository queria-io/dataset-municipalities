{# 町丁字別の年齢別人口の行が、時点・row_order・年齢階級で一意であり、
   時点・行の区分・町丁字の名前・年齢階級でも一意であること。 #}

select as_of_date, row_order, age_group, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, null as row_order, row_type || coalesce(street_address, '') || age_group as age_group, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_type, street_address, age_group
having count(*) > 1
