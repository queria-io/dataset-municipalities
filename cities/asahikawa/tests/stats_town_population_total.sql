{# 町丁の行の和（世帯数・人口）が、総務省「住民基本台帳に基づく人口、人口動態及び世帯数調査」の旭川市の値（総計）と
   一致すること。過去の 1 月 1 日の時点だけを比べる。
   2016-01-01 の世帯数だけは、総務省の値が町丁の行の和より 659 多い（人口は一致する）。理由は分かっていないので、
   差がこのとおりであることを確かめる。 #}

with published(as_of_date, households, total, households_gap) as (
    values
        (date '2016-01-01', 177924, 345288, 659),
        (date '2017-01-01', 177609, 342848, 0),
        (date '2018-01-01', 177815, 340211, 0),
        (date '2019-01-01', 177764, 337392, 0),
        (date '2020-01-01', 177704, 334070, 0),
        (date '2021-01-01', 177937, 331397, 0),
        (date '2022-01-01', 177920, 327960, 0),
        (date '2023-01-01', 177697, 324186, 0),
        (date '2024-01-01', 177396, 320436, 0),
        (date '2025-01-01', 177167, 316183, 0)
),

towns as (
    select as_of_date, sum(household_total) as households, sum(population_total) as total
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select p.as_of_date, p.households, t.households as towns_households, p.total, t.total as towns_total
from published as p
left join towns as t on t.as_of_date = p.as_of_date
where t.households is distinct from p.households - p.households_gap
    or t.total is distinct from p.total
