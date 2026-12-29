{# 町丁別の世帯数と人口で、区ごとの町丁目の行数が、前の時点より減らないこと。町丁目の行が抜けると、区の合計との差の
   許容の中に収まることがあるので、行数でも確かめる（全時点で、減った区は無い）。 #}

with counts as (
    select
        as_of_date,
        city_code,
        count(*) as towns
    from {{ ref('stats_town_population') }}
    where row_type = '町丁目'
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
