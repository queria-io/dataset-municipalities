{# 年齢階級別人口の総数の行が、町丁目別の世帯数と人口（town_population）の同じ時点・同じ行の人口と一致すること
   （同じ区・行の区分・名前であることも）。男女別の人口がある行（市・区・本区・支所・出張所）は、男・女も一致すること。
   町丁目の行は、年齢階級別人口に男女別が無い。2 つの表は同じ Excel から作るので、全時点・全行で一致していて、例外はない。 #}

select
    a.as_of_date,
    a.row_order,
    a.row_type,
    a.street_address,
    a.population_total as by_age,
    t.population_total as by_town
from {{ ref('town_population_by_age') }} as a
left join {{ ref('stats_town_population') }} as t on t.as_of_date = a.as_of_date and t.row_order = a.row_order
where a.age_group = '総数'
    and (
        t.row_order is null
        or t.city_code <> a.city_code
        or t.row_type <> a.row_type
        or t.street_address is distinct from a.street_address
        or t.population_total is distinct from a.population_total
        or (a.row_type <> '町丁目' and t.population_male is distinct from a.population_male)
        or (a.row_type <> '町丁目' and t.population_female is distinct from a.population_female)
    )
