{# 町丁別の年齢別人口で、町丁の行の和が市の行・旧市町村の行と一致すること（人口・男・女）。
   総数は一致する。年齢階級は、階級を秘匿した町があるので、合計の行から町丁の行の和を引いた残りが
   負にならず、残りを階級で足すと秘匿した町の人口の合計になることを確かめる。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地域' then street_address end ignore nulls)
            over (partition by as_of_date, age_group order by row_order rows between unbounded preceding and current row) as area
    from {{ ref('stats_town_population_by_age') }}
),

long as (
    select as_of_date, row_order, row_type, street_address, area, age_group, sex, population
    from ordered
    unpivot include nulls (population for sex in (population_total, population_male, population_female))
),

-- 町丁の行を、属する旧市町村と市の両方に数える
towns as (
    select as_of_date, '市' as level, null as area, row_order, age_group, sex, population
    from long
    where row_type = '町丁'

    union all

    select as_of_date, '地域', area, row_order, age_group, sex, population
    from long
    where row_type = '町丁' and area is not null
),

children as (
    select as_of_date, level, area, age_group, sex, sum(population) as population
    from towns
    group by as_of_date, level, area, age_group, sex
),

hidden as (
    select t.as_of_date, t.level, t.area, t.sex, sum(n.population) as population
    from towns as t
    inner join towns as n
        on n.as_of_date = t.as_of_date and n.level = t.level and n.row_order = t.row_order and n.sex = t.sex
        and n.area is not distinct from t.area and n.age_group = '総数'
    where t.age_group = '0～4歳' and t.population is null
    group by t.as_of_date, t.level, t.area, t.sex
),

compared as (
    select
        p.as_of_date, p.row_type as level, p.street_address as area, p.age_group, p.sex,
        p.population - coalesce(c.population, 0) as rest
    from long as p
    left join children as c
        on c.as_of_date = p.as_of_date and c.level = p.row_type and c.age_group = p.age_group and c.sex = p.sex
        and c.area is not distinct from p.street_address
    where p.row_type in ('市', '地域')
)

select as_of_date, level, area, sex, age_group, rest
from compared
where rest is null or rest < 0 or (age_group = '総数' and rest <> 0)

union all

select c.as_of_date, c.level, c.area, c.sex, null, sum(c.rest)
from compared as c
left join hidden as h
    on h.as_of_date = c.as_of_date and h.level = c.level and h.sex = c.sex and h.area is not distinct from c.area
where c.age_group <> '総数'
group by c.as_of_date, c.level, c.area, c.sex
having sum(c.rest) <> coalesce(max(h.population), 0)
