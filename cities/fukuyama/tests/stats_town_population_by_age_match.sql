{# 町丁別の年齢別人口の総数の行と、町丁別の世帯数と人口の行が、時点・行の区分・名前ごとに 1 対 1 で対応し、
   人口が一致すること。男女別の値がある時点は、男・女も一致すること。
   どちらかの表の行の欠落、値の読み違い、時点のファイルの取り違えで落ちる。 #}

with by_age as (
    select * from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
),

town as (
    select * from {{ ref('stats_town_population') }}
)

select
    coalesce(a.as_of_date, t.as_of_date) as as_of_date,
    coalesce(a.street_address, t.street_address) as street_address,
    a.population_total,
    t.population_total as town_total
from by_age as a
full join town as t
    on t.as_of_date = a.as_of_date and t.row_type = a.row_type and t.street_address is not distinct from a.street_address
where a.population_total is distinct from t.population_total
    or (a.population_male is not null and a.population_male is distinct from t.population_male)
    or (a.population_female is not null and a.population_female is distinct from t.population_female)
