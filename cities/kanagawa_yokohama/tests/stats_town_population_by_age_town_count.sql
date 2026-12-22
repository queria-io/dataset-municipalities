{# 年齢階級別人口で、区ごとの町丁目の行数が、前の時点より減らないこと。町丁目の行が抜けると、区の合計との差の許容の中に
   収まることがあるので、行数でも確かめる（全時点で、減った区は無い）。 #}

with counts as (
    select
        as_of_date,
        city_code,
        count(*) as towns
    from {{ ref('town_population_by_age') }}
    where row_type = '町丁目' and age_group = '総数'
    group by as_of_date, city_code
),

with_previous as (
    select
        *,
        lag(towns) over (partition by city_code order by as_of_date) as previous_towns
    from counts
)

select as_of_date, city_code, towns, previous_towns
from with_previous
where towns < previous_towns
