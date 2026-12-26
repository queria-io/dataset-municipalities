{# 町丁別の世帯数と人口で、区ごとに区の合計の行がちょうど 1 行あり、学区の合計の和と町丁目の和が
   区の合計と一致すること（世帯数・人口・男・女のそれぞれ）。
   学区の決め方（pipelines/town_population.py）を誤ると、町丁目が別の学区に入って和がずれる。 #}

with by_ward as (
    select
        year,
        city_code,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(household_total) filter (where row_type = '学区') as district_household,
        sum(household_total) filter (where row_type = '町丁目') as town_household,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_total) filter (where row_type = '学区') as district_population,
        sum(population_total) filter (where row_type = '町丁目') as town_population,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_male) filter (where row_type = '学区') as district_male,
        sum(population_male) filter (where row_type = '町丁目') as town_male,
        sum(population_female) filter (where row_type = '区') as ward_female,
        sum(population_female) filter (where row_type = '学区') as district_female,
        sum(population_female) filter (where row_type = '町丁目') as town_female
    from {{ ref('stats_town_population') }}
    group by year, city_code
)

select *
from by_ward
where ward_rows <> 1
    or ward_household is distinct from district_household or ward_household is distinct from town_household
    or ward_population is distinct from district_population or ward_population is distinct from town_population
    or ward_male is distinct from district_male or ward_male is distinct from town_male
    or ward_female is distinct from district_female or ward_female is distinct from town_female
