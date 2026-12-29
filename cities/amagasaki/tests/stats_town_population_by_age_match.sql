{# 町丁別の年齢別人口の総数が、同じ時点の町丁別の世帯数と人口（town_population）の人口と一致すること。
   2 つの表は同じファイルから作るが、行の組み立てが別なので、どちらかの表にしか無い行（全市・地区の合計、町丁）があっても、
   値が違っても落ちる（町丁・年齢の行の読み落とし）。秘匿された町丁の人口は、どちらも NULL で一致する。 #}

select
    coalesce(a.as_of_date, t.as_of_date) as as_of_date,
    coalesce(a.row_order, t.row_order) as row_order,
    coalesce(a.row_type, t.row_type) as row_type,
    coalesce(a.street_address, t.street_address) as street_address,
    a.population_total as by_age_total,
    t.population_total as by_town_total
from (
    select as_of_date, row_order, row_type, street_address, population_total
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
) as a
full outer join (
    select as_of_date, row_order, row_type, street_address, population_total
    from {{ ref('stats_town_population') }}
) as t
    on t.as_of_date = a.as_of_date
    and t.row_order = a.row_order
    and t.row_type = a.row_type
    and t.street_address is not distinct from a.street_address
where a.as_of_date is null
    or t.as_of_date is null
    or a.population_total is distinct from t.population_total
