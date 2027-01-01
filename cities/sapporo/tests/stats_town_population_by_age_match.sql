{# 年齢別人口の町丁目の行の総数が、同じ時点（10 月 1 日）の町名・条丁目別の世帯数と人口（town_population）の
   同じ区・同じ名前の町丁目の人口と一致すること。2 つの表は別の CSV で、1998年から 2026年までの全時点・全行で
   一致していて、例外はない。 #}

select a.as_of_date, a.city_code, a.street_address, a.population_total as by_age, t.population_total as by_town
from {{ ref('town_population_by_age') }} as a
left join {{ ref('stats_town_population') }} as t
    on t.as_of_date = a.as_of_date and t.city_code = a.city_code and t.street_address = a.street_address
    and t.row_type = '町丁目'
where a.row_type = '町丁目' and a.age_group = '総数'
    and t.population_total is distinct from a.population_total
