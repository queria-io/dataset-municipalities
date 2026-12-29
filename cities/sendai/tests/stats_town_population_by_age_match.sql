{# 年齢階級別人口の総数の行が、町丁別の世帯数と人口（town_population）の同じ時点・同じ行の人口と一致すること
   （同じ区・行の区分・名前であることも。人口・男・女のそれぞれ）。town_population の行は、年齢階級別人口に総数の行が 1 つあること
   （秘匿された町丁目の行も落とさない）。2 つの表は同じ Excel から作るので、全時点・全行で一致していて、例外はない。 #}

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
        or t.population_male is distinct from a.population_male
        or t.population_female is distinct from a.population_female
    )

union all

select
    t.as_of_date,
    t.row_order,
    t.row_type,
    t.street_address,
    null,
    t.population_total
from {{ ref('stats_town_population') }} as t
left join (
    select as_of_date, row_order, count(*) as n
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
    group by as_of_date, row_order
) as a on a.as_of_date = t.as_of_date and a.row_order = t.row_order
where a.n is distinct from 1
