{# 年齢別人口の時点のうち 2005 年 1 月末以降のものが、すべて町丁目別の世帯数と人口にもあること
   （ward_total の検査は、同じ時点がある行だけを比べるので、時点が抜けると素通りする）。
   最新の時点は、人口の表と年齢別で月が違うことがあるので比べない。 #}

select distinct a.as_of_date
from {{ ref('town_population_by_age') }} as a
where a.as_of_date >= date '2005-01-01'
    and a.as_of_date <> (select max(as_of_date) from {{ ref('town_population_by_age') }})
    and a.as_of_date not in (select as_of_date from {{ ref('stats_town_population') }})
