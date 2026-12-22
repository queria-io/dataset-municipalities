{# 年齢別人口で、各時点・各区の町丁目の行の人口の和が区の行と一致すること（総数と 5 歳階級のそれぞれ）。
   市の行は区の行の和と一致すること。5 歳階級は、町丁目に秘匿（NULL）の行がある区では、町丁目の和が
   区の値以下であること（区の値には秘匿の行の人数が入る）。秘匿の行がない区は一致すること。 #}

with by_group as (
    select
        as_of_date,
        city_code,
        age_group,
        max(population_total) filter (where row_type = '区') as ward,
        max(population_total) filter (where row_type = '市') as city,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(population_total) filter (where row_type = '町丁目') as towns,
        count(*) filter (where row_type = '町丁目' and population_total is null) as town_nulls
    from {{ ref('town_population_by_age') }}
    where row_type in ('区', '市', '町丁目')
    group by as_of_date, city_code, age_group
),

wards as (
    select as_of_date, city_code, age_group, ward, towns, town_nulls
    from by_group
    where city_code <> '01100'
        and (
            ward_rows <> 1
            or (town_nulls = 0 and ward is distinct from towns)
            or (town_nulls > 0 and ward < towns)
        )
),

city as (
    select
        g.as_of_date,
        g.age_group,
        max(g.city) as city,
        sum(g.ward) filter (where g.city_code <> '01100') as wards
    from by_group as g
    group by g.as_of_date, g.age_group
)

select as_of_date, city_code, age_group, ward as expected, towns as actual
from wards

union all

select as_of_date, '01100', age_group, city, wards
from city
where city is distinct from wards
