{# 町丁別の年齢別人口の総数の行と、町丁別の世帯数と人口の行が、時点・行の順番・名前ごとに 1 対 1 で対応し、
   人口が一致すること（年齢別のファイルがある 2009 年 12 月末から）。 #}

with by_age as (
    select * from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
),

town as (
    select * from {{ ref('stats_town_population') }}
    where as_of_date >= date '2009-12-31'
)

select
    coalesce(a.as_of_date, t.as_of_date) as as_of_date,
    coalesce(a.street_address, t.street_address) as street_address,
    a.population_total,
    t.population_total as town_total
from by_age as a
full join town as t
    on t.as_of_date = a.as_of_date and t.row_order = a.row_order and t.street_address = a.street_address
where a.population_total is distinct from t.population_total
