{# 町丁別の世帯数と人口で、地区ごとの町丁の行数が、前の時点より 3 以上減らないこと。
   町丁の行が抜けると地区の合計との差でも落ちるが、人口が 0 の町丁は差が変わらないので、行数でも確かめる。
   実データで減るのは、町の合併や区域の変更による 1〜2 行（最大 2）。例外は無い。 #}

with ordered as (
    select
        *,
        count(*) filter (where row_type = '地区') over (partition by as_of_date order by row_order) as district_order
    from {{ ref('stats_town_population') }}
    where row_type <> '市'
),

counts as (
    select
        as_of_date,
        district_order,
        count(*) filter (where row_type = '町丁') as towns
    from ordered
    group by as_of_date, district_order
),

with_previous as (
    select
        *,
        lag(towns) over (partition by district_order order by as_of_date) as previous_towns
    from counts
)

select as_of_date, district_order, towns, previous_towns
from with_previous
where towns < previous_towns - 2
