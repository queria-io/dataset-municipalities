{# 町丁別の年齢別人口と、町丁別の世帯数と人口の両方にある時点で、町丁の行の順番と名前が一致し、秘匿していない町丁の
   総数・男・女が人口と一致すること。
   原典の 2026-12-01 は、32 町丁の年齢別人口が町丁別の人口より大きい（差の和は計 47・男 28・女 19）。この時点が
   テーブルにあるときは、差がこのとおりであることを確かめる。原典が直ったときは落ちる。 #}

with age as (
    select as_of_date, row_order, street_address, population_total, population_male, population_female
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
),

shared as (
    select distinct as_of_date from age
    where as_of_date in (select as_of_date from {{ ref('stats_town_population') }})
),

population as (
    select as_of_date, row_order, street_address, population_total, population_male, population_female
    from {{ ref('stats_town_population') }}
    where row_type = '町丁' and as_of_date in (select as_of_date from shared)
),

joined as (
    select
        coalesce(a.as_of_date, p.as_of_date) as as_of_date,
        coalesce(a.row_order, p.row_order) as row_order,
        a.street_address as age_name,
        p.street_address as name,
        a.population_total - p.population_total as total,
        a.population_male - p.population_male as male,
        a.population_female - p.population_female as female
    from (select * from age where as_of_date in (select as_of_date from shared)) as a
    full join population as p on p.as_of_date = a.as_of_date and p.row_order = a.row_order
),

differences as (
    select
        as_of_date,
        count(*) as towns,
        sum(total) as total,
        sum(male) as male,
        sum(female) as female
    from joined
    where total <> 0 or male <> 0 or female <> 0
    group by as_of_date
)

select as_of_date, row_order, null as towns, 'name' as problem
from joined
where age_name is distinct from name

union all

select s.as_of_date, null, d.towns, 'sum'
from shared as s
left join differences as d on d.as_of_date = s.as_of_date
where case
    when s.as_of_date = date '2026-12-01'
        then d.towns is distinct from 32 or d.total is distinct from 47 or d.male is distinct from 28 or d.female is distinct from 19
    else d.towns is not null
end
