{# 町丁目別の世帯数と人口で、時点ごとに市の行がちょうど 1 行あり、町丁目の行の和と一致すること
   （世帯数・人口・男・女のそれぞれ。差は 0）。原典に市の行は無く、市の行は取り込み時の町丁目の和なので、
   取り込みより後の行の欠落や重複で落ちる。市全域との照合は pipelines/town_population.py が行う。 #}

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
