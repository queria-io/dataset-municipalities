{# 年齢別人口の総数の行が、同じ時点の世帯数と人口（town_population）の行と、行の区分・町丁・行番号・人口（男女計・男・女）まで一致すること。
   片方にだけある行も許さない。 #}

with population as (
    select * from {{ ref('stats_town_population') }}
),

ages as (
    select * from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
)

select
    coalesce(p.as_of_date, a.as_of_date) as as_of_date,
    coalesce(p.street_address, a.street_address) as street_address
from population as p
full join ages as a
    on a.as_of_date = p.as_of_date and a.row_order = p.row_order
where p.as_of_date is null or a.as_of_date is null
    or p.row_type is distinct from a.row_type
    or p.street_address is distinct from a.street_address
    or p.population_total is distinct from a.population_total
    or p.population_male is distinct from a.population_male
    or p.population_female is distinct from a.population_female
