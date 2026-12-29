{# 町丁目別の世帯数と人口で、区の合計の行がある時点（2009年以降）は、各区に区の合計の行がちょうど 1 行あり、
   町丁目の行の和が区の合計と一致すること（世帯数・人口・男・女のそれぞれ）。区の合計の行の和は市の行と一致し、
   本区の行がある区（北区・須磨区・西区。2012年以降）は、本区と支所・出張所の行の和も区の合計と一致すること。
   2001〜2008年は原典に区の合計の行が無いので検査しない。原典が秘匿する町丁目の値は NULL で、近くの町丁目に合算されているので、
   和が合う。2009年12月から2026年11月までの全時点で一致していて、例外はない。 #}

with by_ward as (
    select
        as_of_date,
        city_code,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(household_total) filter (where row_type = '町丁目') as town_household,
        sum(household_total) filter (where row_type in ('本区', '支所・出張所')) as unit_household,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_total) filter (where row_type = '町丁目') as town_population,
        sum(population_total) filter (where row_type in ('本区', '支所・出張所')) as unit_population,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_male) filter (where row_type = '町丁目') as town_male,
        sum(population_male) filter (where row_type in ('本区', '支所・出張所')) as unit_male,
        sum(population_female) filter (where row_type = '区') as ward_female,
        sum(population_female) filter (where row_type = '町丁目') as town_female,
        sum(population_female) filter (where row_type in ('本区', '支所・出張所')) as unit_female,
        count(*) filter (where row_type = '本区') as unit_rows
    from {{ ref('stats_town_population') }}
    where row_type <> '市'
    group by as_of_date, city_code
),

dated as (
    select *, max(ward_rows) over (partition by as_of_date) as dated_ward_rows
    from by_ward
),

wards as (
    select 'ward ' || city_code as problem, as_of_date, city_code
    from dated
    where dated_ward_rows > 0
        and (
            ward_rows <> 1
            or ward_household is distinct from town_household
            or ward_population is distinct from town_population
            or ward_male is distinct from town_male
            or ward_female is distinct from town_female
            or (
                unit_rows > 0
                and (
                    ward_household is distinct from unit_household
                    or ward_population is distinct from unit_population
                    or ward_male is distinct from unit_male
                    or ward_female is distinct from unit_female
                )
            )
        )
),

city as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as city_rows,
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
where city_rows > 0
    and (
        city_rows <> 1
        or city_household is distinct from ward_household
        or city_population is distinct from ward_population
        or city_male is distinct from ward_male
        or city_female is distinct from ward_female
    )
