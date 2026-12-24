{# 各年の 1 月 1 日の町丁の行の和（世帯数・人口）が、旭川市の公表する全市の値と一致すること。
   原典の CSV には合計の行が無いので、全市の値は市の「地区、年次別世帯数及び人口の推移」の値を持つ。
   町丁の行の欠落・重複・値の読み違いがあると落ちる。表に無い時点（これから増える時点）は比べない。 #}

with published(as_of_date, households, population) as (
    values
        (date '2016-01-01', 177265, 345288),
        (date '2017-01-01', 177609, 342848),
        (date '2018-01-01', 177815, 340211),
        (date '2019-01-01', 177764, 337392),
        (date '2020-01-01', 177704, 334070),
        (date '2021-01-01', 177937, 331397),
        (date '2022-01-01', 177920, 327960),
        (date '2023-01-01', 177697, 324186),
        (date '2024-01-01', 177396, 320436),
        (date '2025-01-01', 177167, 316183)
),

by_date as (
    select as_of_date, sum(household_total) as households, sum(population_total) as population
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select p.as_of_date, b.households, b.population
from published as p
left join by_date as b using (as_of_date)
where b.households is distinct from p.households
    or b.population is distinct from p.population
