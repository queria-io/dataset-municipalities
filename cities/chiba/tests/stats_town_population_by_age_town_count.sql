{# 町丁別の年齢別人口で、区ごとの町丁の行数が、前の時点より 3 以上減らないこと。町丁が抜けても秘匿された町丁なら
   年齢の人口の和は変わらないので、行数でも確かめる。
   年齢別人口は 2016 年 12 月末までは人口 0 の町丁の行を持たないので、人口が 0 になった町丁の分だけ減る。実データで減るのは 1〜2 行（最大 2）。 #}

with counts as (
    select
        as_of_date,
        city_code,
        count(distinct row_order) as towns
    from {{ ref('town_population_by_age') }}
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
