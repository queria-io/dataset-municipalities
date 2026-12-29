{# 福岡市の公称町別の世帯数と人口で、区の合計の行がある時点では、区ごとに区の合計の行がちょうど 1 行あり、
   公称町の行の和が区の合計と一致すること（世帯数・人口・男・女のそれぞれ）。
   区の合計の行は Excel（2001年4月〜2023年12月）にだけあり、CSV の時点（2024年以降の9月末）には無いので、その時点は検査しない。
   原典の値が合わない次の7組（時点・区）は除く。
   - 2005-02-28 南区: 女の人口が区の合計より 12 人多い
   - 2005-05-31 西区: 公称町の和が区の合計より、世帯数が 385、人口が 1,302 少ない
   - 2007-04-30 東区: 女の人口が区の合計より 817 人少ない
   - 2007-04-30 中央区: 世帯数・人口・男が区の合計より 1 少ない
   - 2008-12-31 博多区: 女の人口が区の合計より 1 人少ない
   - 2016-08-31 東区・中央区: 世帯数・人口が区の合計より 100〜400 少ない #}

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
),

dated as (
    select *, max(ward_rows) over (partition by as_of_date) as dated_ward_rows
    from by_ward
)

select *
from dated
where dated_ward_rows > 0
    and (as_of_date, city_code) not in (
        (date '2005-02-28', '40134'),
        (date '2005-05-31', '40135'),
        (date '2007-04-30', '40131'),
        (date '2007-04-30', '40133'),
        (date '2008-12-31', '40132'),
        (date '2016-08-31', '40131'),
        (date '2016-08-31', '40133')
    )
    and (
        ward_rows <> 1
        or ward_household is distinct from town_household
        or ward_population is distinct from town_population
        or ward_male is distinct from town_male
        or ward_female is distinct from town_female
    )
