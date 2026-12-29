{# 町丁別の世帯数と人口で、区ごとの町丁の行数が、前の時点より 3 以上減らないこと。
   町丁の行が抜けると区の合計との差でも落ちるが、行数でも確かめる。
   実データで減るのは、町の合併や区域の変更による 1〜2 行（最大 2）。例外は無い。 #}

with counts as (
    select
        as_of_date,
        city_code,
        count(*) as towns
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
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
where towns < previous_towns - 2
