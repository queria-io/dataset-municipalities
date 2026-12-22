{# 町丁目別の世帯数と人口で、時点・区ごとに区の合計の行がちょうど 1 行あり、町丁目の行の和が
   区の合計と一致すること（世帯数・人口・男・女のそれぞれ。差は 0）。
   人口が少ない町丁目の秘匿（x、NULL）は近隣の町丁目（@）に合算されているので、NULL を除いた和が区の合計と一致する。
   区の読み違いや町丁目の読み落としで和がずれると落ちる。
   例外は 2012 年 12 月末の佐伯区と安芸区だけ。原典の CSV で、佐伯区の 10 町丁目（五月が丘二〜五丁目、美鈴が丘東一・二丁目、
   五日市町大字上河内・下河内・上小深川・下小深川）の区名が安芸区になっていて、佐伯区の町丁目の和が区の合計より、
   安芸区の町丁目の和が区の合計より、同じ 10 町丁目の分だけ小さく・大きくなる。 #}

with exceptions as (
    select *
    from (
        values
        (date '2012-12-31', '34107'),
        (date '2012-12-31', '34108')
    ) as t (as_of_date, city_code)
),

by_ward as (
    select
        as_of_date,
        city_code,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(household_total) filter (where row_type = '町丁目') as town_household,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_total) filter (where row_type = '町丁目') as town_population,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_male) filter (where row_type = '町丁目') as town_male,
        sum(population_female) filter (where row_type = '区') as ward_female,
        sum(population_female) filter (where row_type = '町丁目') as town_female
    from {{ ref('town_population') }}
    group by as_of_date, city_code
)

select b.*
from by_ward as b
left join exceptions as e
    on e.as_of_date = b.as_of_date
    and e.city_code = b.city_code
where b.ward_rows <> 1
    or (
        e.as_of_date is null
        and (
            b.ward_household is distinct from b.town_household
            or b.ward_population is distinct from b.town_population
            or b.ward_male is distinct from b.town_male
            or b.ward_female is distinct from b.town_female
        )
    )
