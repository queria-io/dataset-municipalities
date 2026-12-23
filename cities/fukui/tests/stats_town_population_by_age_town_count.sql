{# 年齢別人口の町丁の数が、最も近い時点の町丁別の世帯数と人口の町丁の数と 3 より多く違わないこと。
   町丁別の世帯数と人口に無い時点（10 月 1 日など）で、末尾の町丁を読み落としたときに落ちる。 #}

with age as (
    select as_of_date, count(distinct row_order) as towns
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date
),

population as (
    select as_of_date, count(*) as towns
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
    group by as_of_date
),

nearest as (
    select a.as_of_date, a.towns, (
        select p.towns from population as p
        order by abs(date_diff('day', a.as_of_date, p.as_of_date)), p.as_of_date
        limit 1
    ) as population_towns
    from age as a
)

select *
from nearest
where population_towns is null or abs(towns - population_towns) > 3
