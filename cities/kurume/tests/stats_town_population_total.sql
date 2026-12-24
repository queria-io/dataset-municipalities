{# 各年の 1 月 1 日の町丁の行の和（世帯数・人口・男・女）が、久留米市の公表する総数と一致すること。
   原典の CSV には合計の行が無いので、総数は市のサイトの「町別人口及び世帯数」の Excel の「総数」の行の値を持つ。
   町丁の行の欠落・重複・値の読み違いがあると落ちる。表に無い時点（これから増える時点）は比べない。 #}

with published(as_of_date, households, population, male, female) as (
    values
        (date '2014-01-01', 126751, 305656, 144726, 160930),
        (date '2015-01-01', 128608, 306173, 145122, 161051),
        (date '2016-01-01', 130252, 306700, 145461, 161239),
        (date '2017-01-01', 131921, 306800, 145468, 161332),
        (date '2018-01-01', 133451, 306461, 145370, 161091),
        (date '2019-01-01', 134793, 306112, 145262, 160850),
        (date '2020-01-01', 136232, 305311, 144973, 160338),
        (date '2021-01-01', 137532, 304666, 144722, 159944),
        (date '2022-01-01', 138383, 303052, 144055, 158997),
        (date '2023-01-01', 140229, 302384, 143648, 158736),
        (date '2024-01-01', 141770, 301518, 143179, 158339),
        (date '2025-01-01', 143271, 300199, 142658, 157541),
        (date '2026-01-01', 144646, 299046, 142030, 157016)
),

by_date as (
    select
        as_of_date,
        sum(household_total) as households,
        sum(population_total) as population,
        sum(population_male) as male,
        sum(population_female) as female
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select p.as_of_date, b.households, b.population, b.male, b.female
from published as p
left join by_date as b using (as_of_date)
where b.households is distinct from p.households
    or b.population is distinct from p.population
    or b.male is distinct from p.male
    or b.female is distinct from p.female
