{# 町丁別の世帯数と人口で、時点・区ごとに区の合計の行がちょうど 1 行あり、町丁の行の和が
   区の合計と一致すること（世帯数・人口・男・女のそれぞれ）。
   区役所・支所・出張所ごとの合計の行は取り込まないので、区の読み違いや町丁の読み落としで和がずれると落ちる。
   人口が少ない町丁の秘匿（X）は近隣の町丁に合算されているので、NULL を除いた和が区の合計と一致する。 #}

with by_ward as (
    select
        as_of_date,
        city_code,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(household_total) filter (where row_type = '町丁') as town_household,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_total) filter (where row_type = '町丁') as town_population,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_male) filter (where row_type = '町丁') as town_male,
        sum(population_female) filter (where row_type = '区') as ward_female,
        sum(population_female) filter (where row_type = '町丁') as town_female
    from {{ ref('stats_town_population') }}
    group by as_of_date, city_code
)

select *
from by_ward
where ward_rows <> 1
    or ward_household is distinct from town_household
    or ward_population is distinct from town_population
    or ward_male is distinct from town_male
    or ward_female is distinct from town_female
