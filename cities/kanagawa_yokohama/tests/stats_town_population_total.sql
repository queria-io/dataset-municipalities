{# 町丁別の世帯数と人口で、各時点の次を確かめる。
   - 区の合計の行の和が、市の合計の行と一致すること（世帯数・人口・男・女。全時点で一致していて、例外はない）
   - どの行も、人口が男と女の和であること。原典が秘匿する行は、世帯数・人口・男・女がすべて NULL で、一部だけ NULL の行は無い
   - 町丁目の行の和が、区の合計の行より多すぎず少なすぎないこと。原典の注記のとおり、区の合計と町丁の合計は一致しない
     （町丁名が現存するものだけを載せる。秘匿の町丁目は合算されず、区の合計にだけ入る）。差（区の合計 − 町丁目の和）は、
     世帯数・人口・男・女のどれも -20 以上で、上限は次のとおりであること。
     - 秘匿の町丁目の行が無い区は 120 以下（全時点で、2003 年までは -19〜41、2004 年からは -1〜108）
     - 秘匿の町丁目の行がある区は、区の合計の 1% 以下（最大は区の合計の 0.46%） #}

with by_ward as (
    select
        as_of_date,
        city_code,
        count(*) filter (where row_type = '町丁目' and population_total is null) as suppressed_towns,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(household_total) filter (where row_type = '町丁目') as town_household,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_total) filter (where row_type = '町丁目') as town_population,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_male) filter (where row_type = '町丁目') as town_male,
        sum(population_female) filter (where row_type = '区') as ward_female,
        sum(population_female) filter (where row_type = '町丁目') as town_female
    from {{ ref('stats_town_population') }}
    where row_type <> '市'
    group by as_of_date, city_code
),

wards as (
    select 'ward ' || city_code as problem, as_of_date, city_code
    from by_ward
    where ward_household - town_household not between -20 and case when suppressed_towns = 0 then 120 else ward_household * 0.01 end
        or ward_population - town_population not between -20 and case when suppressed_towns = 0 then 120 else ward_population * 0.01 end
        or ward_male - town_male not between -20 and case when suppressed_towns = 0 then 120 else ward_male * 0.01 end
        or ward_female - town_female not between -20 and case when suppressed_towns = 0 then 120 else ward_female * 0.01 end
),

city as (
    select
        as_of_date,
        sum(household_total) filter (where row_type = '市') as city_household,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(population_total) filter (where row_type = '市') as city_population,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_male) filter (where row_type = '市') as city_male,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_female) filter (where row_type = '市') as city_female,
        sum(population_female) filter (where row_type = '区') as ward_female
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select problem, as_of_date, city_code
from wards

union all

select 'city', as_of_date, null
from city
where city_household is distinct from ward_household
    or city_population is distinct from ward_population
    or city_male is distinct from ward_male
    or city_female is distinct from ward_female

union all

select 'row ' || row_type, as_of_date, city_code
from {{ ref('stats_town_population') }}
where (population_total is not null and population_total <> population_male + population_female)
    or (population_total is null and (household_total is not null or population_male is not null or population_female is not null))
    or (population_total is not null and (household_total is null or population_male is null or population_female is null))
