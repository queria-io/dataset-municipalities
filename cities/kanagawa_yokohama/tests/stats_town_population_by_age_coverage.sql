{# 年齢階級別人口が、1998年から最新の年まで毎年 1 時点（3 月末。3 月末に 18 区の CSV がそろわない 2013 年は 9 月末）と、
   最新の時点（最新年の 9 月末）にそろい、どの時点も 18 区（鶴見区 14101 から都筑区 14118）の区の合計の行と町丁目の行があること。
   年齢階級は、2019年までが 総数 と 0歳 から 99歳、100歳以上 の 102 階級、2020年からが 総数 と 0歳 から 119歳、120歳以上 の 122 階級。
   時点の取り違えや、CSV の読み落としで年や区や階級が減ると落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(distinct city_code) filter (where row_type = '町丁目') as town_wards,
        count(distinct city_code) filter (where row_type = '区') as ward_codes,
        count(*) filter (where row_type = '区' and age_group = '総数') as ward_rows,
        count(distinct age_group) as age_groups,
        count(*) filter (where row_type = '市') as city_rows
    from {{ ref('town_population_by_age') }}
    group by as_of_date
),

dated as (
    select *, year(as_of_date) as year, row_number() over (partition by year(as_of_date) order by as_of_date) as nth
    from by_date
),

last_year as (
    select max(year) as year from dated
)

select d.as_of_date, d.town_wards, d.ward_codes, d.ward_rows, d.age_groups, d.city_rows, d.nth
from dated as d
where d.town_wards <> 18
    or d.ward_codes <> 18
    or d.ward_rows <> 18
    or d.city_rows <> 0
    or d.age_groups <> case when d.year >= 2020 then 122 else 102 end
    or d.nth > 1 and d.year <> (select year from last_year)
    or d.year < 1998

union all

select null, null, null, null, null, null, e.year
from range(1998, (select year from last_year) + 1) as e(year)
where e.year not in (select year from dated)
