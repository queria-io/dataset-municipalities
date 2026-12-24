{# 町丁別の年齢別人口の総数の行が、同じ時点の町丁別の世帯数と人口の行と、名前ごとに 1 対 1 で対応し、
   人口・男・女が一致すること。年齢別人口は四半期末の値なので、両方の表にある時点だけを比べる。
   12 月末の時点が 1 つも比べられないときも落ちる。 #}

with by_age as (
    select * from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
),

town as (
    select * from {{ ref('stats_town_population') }}
),

shared as (
    select as_of_date from by_age
    intersect
    select as_of_date from town
)

select
    coalesce(a.as_of_date, t.as_of_date) as as_of_date,
    coalesce(a.street_address, t.street_address) as street_address
from (select * from by_age where as_of_date in (select as_of_date from shared)) as a
full join (select * from town where as_of_date in (select as_of_date from shared)) as t
    on t.as_of_date = a.as_of_date and t.row_type = a.row_type and t.street_address is not distinct from a.street_address
where a.population_total is distinct from t.population_total
    or a.population_male is distinct from t.population_male
    or a.population_female is distinct from t.population_female

union all

select d, null
from (values (date '2015-12-31'), (date '2020-12-31')) as v(d)
where d not in (select as_of_date from shared)
