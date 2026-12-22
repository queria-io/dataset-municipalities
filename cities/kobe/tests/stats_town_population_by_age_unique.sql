{# 年齢別人口の行が、時点・原典の行の順番（row_order）・年齢階級で一意であること。 #}

select as_of_date, row_order, age_group, count(*) as n
from {{ ref('town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1
