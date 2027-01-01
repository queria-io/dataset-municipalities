{# 町丁別の世帯数と人口で、時点・区ごとに区の合計の行がちょうど 1 行あり、町丁の行の和が
   区の合計と一致すること（世帯数・人口・男・女のそれぞれ。差は 0）。
   年齢別人口を除く世帯数と人口の列は秘匿されないので、秘匿を理由にした例外は無い。
   例外は、原典に区の合計の行が無い 1989 年 9 月末と 1990 年 9 月末の世帯数だけ（区の合計の行は「年齢・区・男女別人口」の
   人口で補い、世帯数は NULL）。この 2 時点も人口・男・女は「年齢・区・男女別人口」と一致する。
   区の読み違いや町丁の読み落としで和がずれると落ちる。 #}

with by_ward as (
    select
        as_of_date,
        city_code,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(household_total) filter (where row_type = '町丁') as town_household,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_total) filter (where row_type = '町丁') as town_population,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_male) filter (where row_type = '町丁') as town_male,
        sum(population_female) filter (where row_type = '区') as ward_female,
        sum(population_female) filter (where row_type = '町丁') as town_female
    from {{ ref('stats_town_population') }}
    group by as_of_date, city_code
)

select *
from by_ward
where ward_rows <> 1
    or ward_population is distinct from town_population
    or ward_male is distinct from town_male
    or ward_female is distinct from town_female
    or (
        ward_household is distinct from town_household
        and not (ward_household is null and as_of_date in (date '1989-09-30', date '1990-09-30'))
    )
