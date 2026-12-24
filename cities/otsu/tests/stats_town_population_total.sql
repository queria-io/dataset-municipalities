{# 町丁別の世帯数と人口で、学区の行の和が市の行と一致し、町丁の行の和が学区の行・市の行と合うこと。
   学区の町丁の行は、学区の行の次から、次の学区の行の前まで。学区の行が無い時点は、市の行とだけ比べる。
   秘匿の町丁（人口が NULL）がある時点は、町丁の和が学区・市の値以下で、差が秘匿の町丁の数（無ければ 1）につき
   世帯数は 2、人口は 10 まで（pipelines/town_population.py の上限と同じ）。秘匿が無い時点は一致すること。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '学区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
),

points as (
    select
        as_of_date,
        bool_or(row_type = '町丁' and population_total is null) as suppressed,
        count(*) filter (where row_type = '学区') as districts
    from ordered
    group by as_of_date
),

towns as (
    select
        as_of_date, district,
        count(*) filter (where population_total is null) as hidden,
        sum(household_total) as households, sum(population_total) as total,
        sum(population_male) as male, sum(population_female) as female
    from ordered
    where row_type = '町丁'
    group by as_of_date, district
),

comparisons as (
    -- 町丁と学区
    select
        o.as_of_date, o.street_address as area, p.suppressed,
        greatest(t.hidden, 1) as allowance, t.households is not null as has_households,
        o.household_total - t.households as households, o.population_total - t.total as total,
        o.population_male - t.male as male, o.population_female - t.female as female
    from ordered as o
    inner join points as p on p.as_of_date = o.as_of_date
    left join towns as t on t.as_of_date = o.as_of_date and t.district = o.street_address
    where o.row_type = '学区'

    union all

    -- 町丁と市
    select
        o.as_of_date, null, p.suppressed,
        t.allowance, t.households is not null,
        o.household_total - t.households, o.population_total - t.total,
        o.population_male - t.male, o.population_female - t.female
    from ordered as o
    inner join points as p on p.as_of_date = o.as_of_date
    left join (
        select
            as_of_date, greatest(sum(hidden), 1) as allowance,
            sum(households) as households, sum(total) as total, sum(male) as male, sum(female) as female
        from towns
        group by as_of_date
    ) as t on t.as_of_date = o.as_of_date
    where o.row_type = '市'
)

select as_of_date, area, households, total, male, female
from comparisons
where total is null or male is null or female is null
    or least(total, male, female) < 0
    or total > 10 * allowance
    or (not suppressed and (total <> 0 or male <> 0 or female <> 0))
    or (has_households and (households is null or households < 0 or households > 2 * allowance or (not suppressed and households <> 0)))

union all

-- 学区の行がある時点は、学区の和が市と一致する
select c.as_of_date, '学区の和', c.household_total - d.households, c.population_total - d.total,
    c.population_male - d.male, c.population_female - d.female
from ordered as c
inner join (
    select
        as_of_date, sum(household_total) as households, sum(population_total) as total,
        sum(population_male) as male, sum(population_female) as female
    from ordered
    where row_type = '学区'
    group by as_of_date
) as d on d.as_of_date = c.as_of_date
where c.row_type = '市'
    and (c.household_total is distinct from d.households or c.population_total is distinct from d.total
        or c.population_male is distinct from d.male or c.population_female is distinct from d.female)
