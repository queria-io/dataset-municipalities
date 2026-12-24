{# 各年の 1 月 1 日の町丁の行の和（世帯数・人口・男・女）が、金沢市の公表する全市の値と一致すること。
   町丁の行の元の CSV には合計の行が無いので、全市の値は市の「年齢別人口・世帯数」の値（男女は各歳の和）を持つ。
   町丁の行の欠落・重複・値の読み違いがあると落ちる。表に無い時点（これから増える時点）は比べない。 #}

with published(as_of_date, households, population, male, female) as (
    values
        (date '2013-01-01', 195401, 451779, 217808, 233971),
        (date '2014-01-01', 197250, 452144, 218195, 233949),
        (date '2015-01-01', 199650, 453081, 218791, 234290),
        (date '2016-01-01', 202172, 454367, 219617, 234750),
        (date '2017-01-01', 203790, 454497, 219541, 234956),
        (date '2018-01-01', 205355, 454416, 219561, 234855),
        (date '2019-01-01', 206477, 453654, 219168, 234486),
        (date '2020-01-01', 208049, 452220, 218461, 233759),
        (date '2021-01-01', 209636, 451018, 217896, 233122),
        (date '2022-01-01', 210632, 448702, 216662, 232040),
        (date '2023-01-01', 212185, 447181, 215833, 231348),
        (date '2024-01-01', 213513, 444996, 214606, 230390),
        (date '2025-01-01', 214900, 443123, 213712, 229411),
        (date '2026-01-01', 216925, 441947, 213188, 228759)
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
