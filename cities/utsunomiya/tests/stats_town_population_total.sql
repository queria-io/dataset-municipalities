{# 町丁別の世帯数と人口で、町丁の行の和が市の行と一致し（世帯数・人口・男・女のそれぞれ。差は 0）、
   市の行が各時点に 1 行あること。市の行は町丁のファイルとは別の全市のファイルの値なので、
   町丁の行の欠落・重複・値の読み違いがあると落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as city_rows,
        count(*) filter (where row_type not in ('市', '町丁')) as other_rows,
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
    or other_rows <> 0
    or city_household is distinct from town_household
    or city_population is distinct from town_population
    or city_male is distinct from town_male
    or city_female is distinct from town_female
