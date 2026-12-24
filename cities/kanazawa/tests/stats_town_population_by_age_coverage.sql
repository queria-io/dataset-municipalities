{# 町丁別の年齢別人口の時点が、町丁別の世帯数と人口の時点と同じであること。どちらかの表の時点の欠落で落ちる。 #}

with by_age as (select distinct as_of_date from {{ ref('stats_town_population_by_age') }}),

town as (select distinct as_of_date from {{ ref('stats_town_population') }})

select coalesce(a.as_of_date, t.as_of_date) as as_of_date
from by_age as a
full join town as t using (as_of_date)
where a.as_of_date is null or t.as_of_date is null
