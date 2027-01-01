{# 町丁別の年齢別人口の総数が、同じ時点の町丁別の世帯数と人口（town_population）の人口と一致すること。
   2 つの表は同じファイルから作るが、行の組み立てが別なので、どちらかの表にしか無い区の合計・町丁があっても、
   値が違っても落ちる（町丁・年齢の行の読み落とし）。年齢別人口には、1989 年 9 月末と 1990 年 9 月末の区の合計の行が無い
   （town_population にはあるが、年齢別の総数と比べない）。 #}

select
    coalesce(a.as_of_date, t.as_of_date) as as_of_date,
    coalesce(a.city_code, t.city_code) as city_code,
    coalesce(a.row_type, t.row_type) as row_type,
    coalesce(a.street_address, t.street_address) as street_address,
    a.population_total as by_age_total,
    t.population_total as by_town_total
from (
    select as_of_date, city_code, row_type, street_address, population_total
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
) as a
full outer join (
    select as_of_date, city_code, row_type, street_address, population_total
    from {{ ref('stats_town_population') }}
    where not (row_type = '区' and as_of_date in (date '1989-09-30', date '1990-09-30'))
) as t
    on t.as_of_date = a.as_of_date
    and t.city_code = a.city_code
    and t.row_type = a.row_type
    and t.street_address is not distinct from a.street_address
where a.as_of_date is null
    or t.as_of_date is null
    or a.population_total is distinct from t.population_total
