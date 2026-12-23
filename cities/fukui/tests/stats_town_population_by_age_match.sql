{# 町丁別の年齢別人口と、町丁別の世帯数と人口の両方にある時点で、町丁の行の順番と名前が一致し、秘匿していない町丁の
   総数・男・女と人口の差（差のある町丁の数と、差の和）が、取り込むときに source に記録した値と一致すること。 #}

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
        count(*) filter (where total <> 0 or male <> 0 or female <> 0) as towns,
        coalesce(sum(total), 0) as total,
        coalesce(sum(male), 0) as male,
        coalesce(sum(female), 0) as female
    from joined
    group by as_of_date
),

recorded as (
    select
        cast(as_of_date as date) as as_of_date,
        try_cast(difference_towns as integer) as towns,
        try_cast(difference_total as integer) as total,
        try_cast(difference_male as integer) as male,
        try_cast(difference_female as integer) as female
    from {{ ref('raw_stats_town_population_source') }}
    where kind = 'chochonenrei'
)

select as_of_date, row_order, null as towns, 'name' as problem
from joined
where age_name is distinct from name

union all

select s.as_of_date, null, d.towns, 'difference'
from shared as s
left join differences as d on d.as_of_date = s.as_of_date
left join recorded as r on r.as_of_date = s.as_of_date
where d.towns is distinct from r.towns
    or d.total is distinct from r.total
    or d.male is distinct from r.male
    or d.female is distinct from r.female
