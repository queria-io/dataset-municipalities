{# 年齢別人口の時点が、世帯数と人口（town_population）の時点と同じであること。 #}

with population as (
    select distinct as_of_date from {{ ref('stats_town_population') }}
),

ages as (
    select distinct as_of_date from {{ ref('stats_town_population_by_age') }}
)

select coalesce(p.as_of_date, a.as_of_date) as as_of_date
from population as p
full join ages as a using (as_of_date)
where p.as_of_date is null or a.as_of_date is null
