{# 町の小計の行（「大通東」「南東」）が、同じ区・同じ時点の条丁目の行（名前から条と丁目の数字を除いた形が小計の名前と
   同じ行）の和と一致すること（世帯数・人口・男・女）。町の小計の決め方（pipelines/town_population.py）が
   名前で決めるので、原典の小計の値が条丁目の和と合わない時点があれば落ちる。 #}

with towns as (
    select
        *,
        regexp_replace(street_address, '[0-9]+(条|丁目)', '', 'g') as family
    from {{ ref('stats_town_population') }}
    where row_type = '町丁目' and regexp_matches(street_address, '[0-9]+丁目')
),

subtotals as (
    select *, regexp_replace(street_address, '\((条丁目|丁目)\)$', '') as family
    from {{ ref('stats_town_population') }}
    where row_type = '町小計'
)

select
    s.as_of_date,
    s.city_code,
    s.street_address,
    s.household_total,
    sum(t.household_total) as town_household,
    s.population_total,
    sum(t.population_total) as town_population
from subtotals as s
left join towns as t
    on t.as_of_date = s.as_of_date and t.city_code = s.city_code and t.family = s.family
group by s.as_of_date, s.city_code, s.street_address, s.household_total, s.population_total, s.population_male, s.population_female
having count(t.row_order) = 0
    or s.household_total <> sum(t.household_total)
    or s.population_total <> sum(t.population_total)
    or s.population_male <> sum(t.population_male)
    or s.population_female <> sum(t.population_female)
