{# 町丁目別の年齢別人口で、区ごとの町丁目数が、前の時点より 3 以上減らないこと。町丁目が抜けても人口の和は
   秘匿された町丁目（値が NULL）では変わらないので、町丁目数でも確かめる。
   実データで減るのは、町の合併や区域の変更による 1〜2 町丁目（最大 2）。例外は 2005 年 12 月末の安佐南区（5 町丁目）。 #}

with counts as (
    select
        as_of_date,
        city_code,
        count(distinct row_order) as towns
    from {{ ref('town_population_by_age') }}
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
    and not (as_of_date = date '2005-12-31' and city_code = '34105')
