{# 町丁別の世帯数と人口で、時点ごとに総計（row_type = '市'）がちょうど 1 行あり、町丁の行（row_type = '町丁'）の和が総計と一致すること
   （世帯数・人口・男・女のそれぞれ。差は 0）。原典の秘匿は、町丁の値を 0 にして近隣の町丁に足し上げる形なので、和はぴったり合う。
   町丁の読み違いと、町丁の読み落としで和がずれると落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as city_rows,
        count(*) filter (where row_type = '町丁') as town_rows,
        sum(household_total) filter (where row_type = '市') as city_household,
        sum(household_total) filter (where row_type = '町丁') as town_household,
        sum(population_total) filter (where row_type = '市') as city_population,
        sum(population_total) filter (where row_type = '町丁') as town_population,
        sum(population_male) filter (where row_type = '市') as city_male,
        sum(population_male) filter (where row_type = '町丁') as town_male,
        sum(population_female) filter (where row_type = '市') as city_female,
        sum(population_female) filter (where row_type = '町丁') as town_female
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select *
from by_date
where city_rows <> 1
    or town_rows = 0
    or city_household is distinct from town_household
    or city_population is distinct from town_population
    or city_male is distinct from town_male
    or city_female is distinct from town_female
