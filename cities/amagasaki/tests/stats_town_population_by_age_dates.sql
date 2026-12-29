{# 年齢別人口の時点が、町丁別の世帯数と人口の時点と同じであること（district_total と match の検査は、同じ時点がある行だけを比べるので、
   時点が抜けると素通りする）。どちらかにしかない時点があると落ちる。 #}

select as_of_date, 'by_age only' as problem
from (select distinct as_of_date from {{ ref('town_population_by_age') }})
where as_of_date not in (select as_of_date from {{ ref('stats_town_population') }})

union all

select as_of_date, 'town_population only' as problem
from (select distinct as_of_date from {{ ref('stats_town_population') }})
where as_of_date not in (select as_of_date from {{ ref('town_population_by_age') }})
