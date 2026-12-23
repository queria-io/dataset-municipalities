{# 町丁は一度載った後の時点にも同じ名前で載ること。 #}

with towns as (
    select distinct as_of_date, street_address from {{ ref('stats_town_population_by_age') }} where row_type = '町丁'
),

firsts as (
    select street_address, min(as_of_date) as first_date from towns group by street_address
),

dates as (
    select distinct as_of_date from towns
)

select d.as_of_date, f.street_address
from firsts as f
join dates as d on d.as_of_date > f.first_date
left join towns as t on t.as_of_date = d.as_of_date and t.street_address = f.street_address
where t.street_address is null
