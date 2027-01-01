{# 年齢別人口の時点が、すべて町丁別の世帯数と人口にもあること（match と ward_total の検査は、同じ時点がある行だけを比べるので、
   時点が抜けると素通りする）。人口の表に無いのは、次の時点だけ。
   2011 年 3 月末と 2012 年 3 月末（人口の表は 2011 年 1 月末と 12 月末）と、最新の時点（人口の表と月が違う）。 #}

select distinct a.as_of_date
from {{ ref('town_population_by_age') }} as a
where a.as_of_date not in (select as_of_date from {{ ref('stats_town_population') }})
    and a.as_of_date not in (date '2011-03-31', date '2012-03-31')
    and a.as_of_date <> (select max(as_of_date) from {{ ref('town_population_by_age') }})
