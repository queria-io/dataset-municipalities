{# 町丁字別の世帯数と人口で、時点ごとに全市の行（row_type = '市'）がちょうど 1 行あり、地区の行（row_type = '地区'）が 12 行あり、
   地区の行の和が全市と一致し、町の行（row_type = '町'。丁目・字に分けた町は、その町の合計の行）の和が、全市と、地区ごとの地区の行のそれぞれと一致すること
   （世帯数・人口・男・女のそれぞれ。差は 0）。原典に秘匿は無いので、和はぴったり合う。
   地区や町の読み違いと、町の読み落としで和がずれると落ちる。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
),

by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as city_rows,
        count(*) filter (where row_type = '地区') as district_rows,
        sum(household_total) filter (where row_type = '市') as city_household,
        sum(household_total) filter (where row_type = '地区') as district_household,
        sum(household_total) filter (where row_type = '町') as town_household,
        sum(population_total) filter (where row_type = '市') as city_population,
        sum(population_total) filter (where row_type = '地区') as district_population,
        sum(population_total) filter (where row_type = '町') as town_population,
        sum(population_male) filter (where row_type = '市') as city_male,
        sum(population_male) filter (where row_type = '地区') as district_male,
        sum(population_male) filter (where row_type = '町') as town_male,
        sum(population_female) filter (where row_type = '市') as city_female,
        sum(population_female) filter (where row_type = '地区') as district_female,
        sum(population_female) filter (where row_type = '町') as town_female
    from ordered
    group by as_of_date
),

by_district as (
    select
        as_of_date,
        district,
        sum(household_total) filter (where row_type = '地区') as district_household,
        sum(household_total) filter (where row_type = '町') as town_household,
        sum(population_total) filter (where row_type = '地区') as district_population,
        sum(population_total) filter (where row_type = '町') as town_population,
        sum(population_male) filter (where row_type = '地区') as district_male,
        sum(population_male) filter (where row_type = '町') as town_male,
        sum(population_female) filter (where row_type = '地区') as district_female,
        sum(population_female) filter (where row_type = '町') as town_female
    from ordered
    where row_type in ('地区', '町')
    group by as_of_date, district
)

select as_of_date, null as district, 'city' as problem
from by_date
where city_rows <> 1
    or district_rows <> 12
    or city_household is distinct from district_household
    or city_household is distinct from town_household
    or city_population is distinct from district_population
    or city_population is distinct from town_population
    or city_male is distinct from district_male
    or city_male is distinct from town_male
    or city_female is distinct from district_female
    or city_female is distinct from town_female

union all

select as_of_date, district, 'district' as problem
from by_district
where district is null
    or district_household is distinct from town_household
    or district_population is distinct from town_population
    or district_male is distinct from town_male
    or district_female is distinct from town_female
