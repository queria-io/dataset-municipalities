{# 町丁別の世帯数と人口の町丁の行数が、区ごとに前の時点から大きく減らないこと。
   2024 年 7 月から原典は人口と世帯数が 0 の町丁を載せなくなり、2024 年 1 月 1 日から 2025 年 1 月 1 日で
   桜区が 3、ほかの 6 区が 1 ずつ減る。これが実データの最小の増減（-3）で、これより多く減ると落ちる。
   町丁の行の読み落としで行数が減ると落ちる。 #}

with counts as (
    select as_of_date, city_code, count(*) as towns
    from {{ ref('town_population') }}
    group by as_of_date, city_code
),

changes as (
    select
        as_of_date,
        city_code,
        towns,
        lag(towns) over (partition by city_code order by as_of_date) as previous_towns
    from counts
)

select *
from changes
where previous_towns - towns > 3
