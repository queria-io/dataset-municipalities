{# 町丁別の世帯数と人口で、時点ごとに全市の合計の行がちょうど 1 行、地区の合計の行がちょうど 6 行あり、
   地区ごとの町丁の行の和が地区の合計の行と、地区の合計の行の和が全市の合計の行と一致すること
   （世帯数・人口・男・女のそれぞれ。差は 0）。
   町丁の行は、直前の地区の合計の行の地区に属する。秘匿された町丁の列は NULL で和に入らないが、
   原典はその数字を最寄りの町丁の行に合算しているので、和は一致する。例外は無い。
   地区の読み違いや町丁の読み落としで和がずれると落ちる。 #}

with ordered as (
    select
        *,
        count(*) filter (where row_type = '地区') over (partition by as_of_date order by row_order) as district_order
    from {{ ref('stats_town_population') }}
    where row_type <> '市'
),

by_district as (
    select
        as_of_date,
        district_order,
        count(*) filter (where row_type = '地区') as district_rows,
        sum(household_total) filter (where row_type = '地区') as district_household,
        sum(household_total) filter (where row_type = '町丁') as town_household,
        sum(population_total) filter (where row_type = '地区') as district_population,
        sum(population_total) filter (where row_type = '町丁') as town_population,
        sum(population_male) filter (where row_type = '地区') as district_male,
        sum(population_male) filter (where row_type = '町丁') as town_male,
        sum(population_female) filter (where row_type = '地区') as district_female,
        sum(population_female) filter (where row_type = '町丁') as town_female
    from ordered
    group by as_of_date, district_order
),

by_city as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as city_rows,
        count(*) filter (where row_type = '地区') as district_rows,
        sum(household_total) filter (where row_type = '市') as city_household,
        sum(household_total) filter (where row_type = '地区') as district_household,
        sum(population_total) filter (where row_type = '市') as city_population,
        sum(population_total) filter (where row_type = '地区') as district_population,
        sum(population_male) filter (where row_type = '市') as city_male,
        sum(population_male) filter (where row_type = '地区') as district_male,
        sum(population_female) filter (where row_type = '市') as city_female,
        sum(population_female) filter (where row_type = '地区') as district_female
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select as_of_date, district_order, 'town sum' as problem
from by_district
where district_rows <> 1
    or district_population is distinct from town_population
    or district_male is distinct from town_male
    or district_female is distinct from town_female
    or district_household is distinct from town_household

union all

select as_of_date, null as district_order, 'district sum' as problem
from by_city
where city_rows <> 1
    or district_rows <> 6
    or city_population is distinct from district_population
    or city_male is distinct from district_male
    or city_female is distinct from district_female
    or city_household is distinct from district_household
