{# 町名・条丁目別の世帯数と人口で、各時点・各区に区の合計の行がちょうど 1 行あり、町丁目の行の和が
   区の合計と一致すること（世帯数・人口・男・女のそれぞれ）。区の小計の行（北区と南区の出張所別。2012年7月まで）が
   ある区は、小計の和も区の合計と一致すること。各時点の市の合計の行は、区の合計の和と一致すること。
   町の小計と町丁目の決め方（pipelines/town_population.py）を誤ると、町の小計が町丁目に入って和がずれる。
   1998年10月から 2026年10月までの全時点で一致していて、例外はない。 #}

with by_ward as (
    select
        as_of_date,
        city_code,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(household_total) filter (where row_type = '町丁目') as town_household,
        sum(household_total) filter (where row_type = '区小計') as sub_household,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_total) filter (where row_type = '町丁目') as town_population,
        sum(population_total) filter (where row_type = '区小計') as sub_population,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_male) filter (where row_type = '町丁目') as town_male,
        sum(population_male) filter (where row_type = '区小計') as sub_male,
        sum(population_female) filter (where row_type = '区') as ward_female,
        sum(population_female) filter (where row_type = '町丁目') as town_female,
        sum(population_female) filter (where row_type = '区小計') as sub_female,
        count(*) filter (where row_type = '区小計') as sub_rows
    from {{ ref('stats_town_population') }}
    where row_type <> '市'
    group by as_of_date, city_code
),

wards as (
    select 'ward ' || city_code as problem, as_of_date, city_code
    from by_ward
    where ward_rows <> 1
        or ward_household is distinct from town_household
        or ward_population is distinct from town_population
        or ward_male is distinct from town_male
        or ward_female is distinct from town_female
        or (
            sub_rows > 0
            and (
                ward_household is distinct from sub_household
                or ward_population is distinct from sub_population
                or ward_male is distinct from sub_male
                or ward_female is distinct from sub_female
            )
        )
),

city as (
    select
        c.as_of_date,
        count(*) filter (where c.row_type = '市') as city_rows,
        sum(c.household_total) filter (where c.row_type = '市') as city_household,
        sum(c.household_total) filter (where c.row_type = '区') as ward_household,
        sum(c.population_total) filter (where c.row_type = '市') as city_population,
        sum(c.population_total) filter (where c.row_type = '区') as ward_population,
        sum(c.population_male) filter (where c.row_type = '市') as city_male,
        sum(c.population_male) filter (where c.row_type = '区') as ward_male,
        sum(c.population_female) filter (where c.row_type = '市') as city_female,
        sum(c.population_female) filter (where c.row_type = '区') as ward_female
    from {{ ref('stats_town_population') }} as c
    group by c.as_of_date
)

select problem, as_of_date, city_code
from wards

union all

select 'city', as_of_date, null
from city
where city_rows <> 1
    or city_household is distinct from ward_household
    or city_population is distinct from ward_population
    or city_male is distinct from ward_male
    or city_female is distinct from ward_female
