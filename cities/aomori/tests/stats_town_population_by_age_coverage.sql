{# 町丁別の年齢別人口が、町丁別の世帯数と人口の時点のうち 2009 年 12 月末からのすべての時点にあり、
   それより前の時点には無いこと。 #}

with population as (
    select distinct as_of_date from {{ ref('stats_town_population') }}
    where as_of_date >= date '2009-12-31'
),

by_age as (
    select distinct as_of_date from {{ ref('stats_town_population_by_age') }}
)

select coalesce(p.as_of_date, a.as_of_date) as as_of_date
from population as p
full join by_age as a on a.as_of_date = p.as_of_date
where p.as_of_date is null or a.as_of_date is null
