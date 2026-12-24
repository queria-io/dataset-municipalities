{# 町丁の行の和（世帯数・人口・男・女）が、総務省「住民基本台帳に基づく人口、人口動態及び世帯数調査」の青森市の値と
   一致すること。2007-03-31 は同じ日の値（日本人住民）、ほかは 1 月 1 日の値（総計）で、
   2013-12-31 の時点は 2014-01-01 の値と比べる。過去の時点だけを比べる。 #}

with published(as_of_date, households, total, male, female) as (
    values
        (date '2007-03-31', 130489, 311101, 146080, 165021),
        (date '2013-12-31', 136339, 298416, 139271, 159145),
        (date '2015-01-01', 136561, 295898, 138135, 157763),
        (date '2016-01-01', 136713, 293066, 136644, 156422),
        (date '2017-01-01', 136744, 290137, 135293, 154844),
        (date '2018-01-01', 136975, 287574, 134094, 153480),
        (date '2019-01-01', 137006, 284531, 132681, 151850),
        (date '2020-01-01', 136888, 281232, 131161, 150071),
        (date '2021-01-01', 137347, 278446, 129832, 148614),
        (date '2022-01-01', 137258, 275099, 128254, 146845),
        (date '2023-01-01', 137074, 271544, 126768, 144776),
        (date '2024-01-01', 136648, 267520, 124900, 142620),
        (date '2025-01-01', 136186, 263512, 123008, 140504),
        (date '2026-01-01', 135626, 259352, 121085, 138267)
),

towns as (
    select
        as_of_date,
        sum(household_total) as households, sum(population_total) as total,
        sum(population_male) as male, sum(population_female) as female
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select p.as_of_date, p.total, t.total as towns_total
from published as p
left join towns as t on t.as_of_date = p.as_of_date
where t.households is distinct from p.households
    or t.total is distinct from p.total
    or t.male is distinct from p.male
    or t.female is distinct from p.female
