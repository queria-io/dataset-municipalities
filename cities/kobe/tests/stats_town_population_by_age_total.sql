{# 年齢階級別人口で、区の合計の行がある時点（2009年以降）は、各区の町丁目の行の人口の和が区の行と、年齢階級（と総数）ごとに一致すること。
   区の行の和は市の行と、本区と支所・出張所の行の和は区の行と一致すること。
   原典が秘匿する町丁目の値は NULL で、近くの町丁目に合算されているので、和が合う。 #}

with by_group as (
    select
        as_of_date,
        city_code,
        age_group,
        max(population_total) filter (where row_type = '区') as ward,
        max(population_total) filter (where row_type = '市') as city,
        sum(population_total) filter (where row_type = '町丁目') as towns,
        sum(population_total) filter (where row_type in ('本区', '支所・出張所')) as units,
        count(*) filter (where row_type = '区') as ward_rows,
        count(*) filter (where row_type = '本区') as unit_rows
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code, age_group
),

dated as (
    select *, max(ward_rows) over (partition by as_of_date) as dated_ward_rows
    from by_group
)

select as_of_date, city_code, age_group, ward as expected, towns as actual, 'towns' as kind
from dated
where dated_ward_rows > 0 and city_code <> '28100' and (ward_rows <> 1 or ward is distinct from towns)

union all

select as_of_date, city_code, age_group, ward, units, 'units'
from dated
where dated_ward_rows > 0 and unit_rows > 0 and ward is distinct from units

union all

select as_of_date, '28100', age_group, max(city), sum(ward), 'city'
from dated
where dated_ward_rows > 0
group by as_of_date, age_group
having max(city) is distinct from sum(ward)
