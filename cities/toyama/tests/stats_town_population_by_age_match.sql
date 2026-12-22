{# 町丁別の年齢別人口で、行の区分（市・地域・地区・町丁）の階層の和が、総数と年齢階級のそれぞれ（人口・男・女）で合うこと。
   - 町丁の和が、地区ごとの地区の行と一致する。地区の和が、地域ごとの地域の行と一致する。地域の和が、市の行と一致する
   - 子の行に秘匿（NULL）が含まれるときは、親の行の値は子の和以上（子に隠れた人数が親には入っている）
   - 親の行が秘匿（NULL）のときは比べない
   - 原典の 2022-03-31 は、富山地域の行の 33歳の男と人口が、地区の行の和より 1 大きい（市の行は地区の和と合っている）。
     この 1 を引いて比べる。原典が直ったときは、この差が無くなって落ちる
   町丁の読み違いや読み落としで和がずれると落ちる。 #}

with blocks as (
    select distinct as_of_date, row_order, row_type, street_address
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
),

located as (
    select
        *,
        last_value(case when row_type = '地域' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as region_,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district_
    from blocks
),

rows_ as (
    select
        a.as_of_date,
        a.row_type,
        case when a.row_type in ('地域', '地区', '町丁') then l.region_ end as region,
        case when a.row_type in ('地区', '町丁') then l.district_ end as district,
        a.age_group,
        a.population_total - (case when is_diff then 1 else 0 end) as population_total,
        a.population_male - (case when is_diff then 1 else 0 end) as population_male,
        a.population_female
    from (
        select
            *,
            as_of_date = date '2022-03-31' and row_type = '地域' and street_address = '富山地域' and age_group = '33歳' as is_diff
        from {{ ref('stats_town_population_by_age') }}
    ) as a
    inner join located as l on l.as_of_date = a.as_of_date and l.row_order = a.row_order
),

children as (
    select
        as_of_date, 'district' as level, region, district, age_group,
        sum(population_total) as total, sum(population_male) as male, sum(population_female) as female,
        count(*) filter (where population_total is null) as unknown_total,
        count(*) filter (where population_male is null) as unknown_male,
        count(*) filter (where population_female is null) as unknown_female
    from rows_
    where row_type = '町丁'
    group by as_of_date, region, district, age_group

    union all

    select
        as_of_date, 'region', region, null, age_group,
        sum(population_total), sum(population_male), sum(population_female),
        count(*) filter (where population_total is null),
        count(*) filter (where population_male is null),
        count(*) filter (where population_female is null)
    from rows_
    where row_type = '地区'
    group by as_of_date, region, age_group

    union all

    select
        as_of_date, 'city', null, null, age_group,
        sum(population_total), sum(population_male), sum(population_female),
        count(*) filter (where population_total is null),
        count(*) filter (where population_male is null),
        count(*) filter (where population_female is null)
    from rows_
    where row_type = '地域'
    group by as_of_date, age_group
),

parents as (
    select as_of_date, 'district' as level, region, district, age_group, population_total, population_male, population_female
    from rows_
    where row_type = '地区'

    union all

    select as_of_date, 'region', region, null, age_group, population_total, population_male, population_female
    from rows_
    where row_type = '地域'

    union all

    select as_of_date, 'city', null, null, age_group, population_total, population_male, population_female
    from rows_
    where row_type = '市'
)

select c.as_of_date, c.level, c.region, c.district, c.age_group, c.total, p.population_total, 'no parent' as problem
from children as c
left join parents as p
    on p.as_of_date = c.as_of_date
    and p.level = c.level
    and p.region is not distinct from c.region
    and p.district is not distinct from c.district
    and p.age_group = c.age_group
where p.as_of_date is null

union all

select c.as_of_date, c.level, c.region, c.district, c.age_group, c.total, p.population_total, 'sum differs' as problem
from children as c
inner join parents as p
    on p.as_of_date = c.as_of_date
    and p.level = c.level
    and p.region is not distinct from c.region
    and p.district is not distinct from c.district
    and p.age_group = c.age_group
where (p.population_total is not null and (case when c.unknown_total = 0 then c.total <> p.population_total else c.total > p.population_total end))
    or (p.population_male is not null and (case when c.unknown_male = 0 then c.male <> p.population_male else c.male > p.population_male end))
    or (p.population_female is not null and (case when c.unknown_female = 0 then c.female <> p.population_female else c.female > p.population_female end))
