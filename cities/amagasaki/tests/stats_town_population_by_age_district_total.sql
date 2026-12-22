{# 町丁別の年齢別人口で、時点・年齢階級（総数を含む）ごとに、町丁の行の和が地区の合計の行と、
   地区の合計の行の和が全市の合計の行と一致すること。差は 0。
   秘匿された町丁の人口は NULL で和に入らないが、原典はその数字を最寄りの町丁の行に合算しているので、和は一致する。例外は無い。
   町丁の読み落としや、地区の読み違いで和がずれると落ちる（秘匿された町丁を落としても、されていない町丁を落としても）。 #}

with ordered as (
    select
        *,
        count(*) filter (where row_type = '地区') over (partition by as_of_date, age_group order by row_order) as district_order
    from {{ ref('town_population_by_age') }}
    where row_type <> '市'
),

by_district as (
    select
        as_of_date,
        district_order,
        age_group,
        count(*) filter (where row_type = '地区') as district_rows,
        sum(population_total) filter (where row_type = '地区') as district_value,
        sum(population_total) filter (where row_type = '町丁') as town_value
    from ordered
    group by as_of_date, district_order, age_group
),

by_city as (
    select
        as_of_date,
        age_group,
        count(*) filter (where row_type = '市') as city_rows,
        count(*) filter (where row_type = '地区') as district_rows,
        sum(population_total) filter (where row_type = '市') as city_value,
        sum(population_total) filter (where row_type = '地区') as district_value
    from {{ ref('town_population_by_age') }}
    group by as_of_date, age_group
)

select as_of_date, district_order, age_group, 'town sum' as problem
from by_district
where district_rows <> 1
    or district_value is distinct from town_value

union all

select as_of_date, null as district_order, age_group, 'district sum' as problem
from by_city
where city_rows <> 1
    or district_rows <> 6
    or city_value is distinct from district_value
