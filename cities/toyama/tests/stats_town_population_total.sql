{# 町丁別の世帯数と人口で、行の区分（市・地域・地区・町丁）の階層の和が合うこと
   （世帯数・人口・男・女のそれぞれ。差は 0）。
   - 市の行がちょうど 1 行ある。原典の最新の時点のファイルに市の合計の行が無いときだけ 0 行（2026-11-30）で、このときは市の行の比較を飛ばす
   - 地域の行が 7 行ある。地域の行の和が市の行と一致する
   - 地区の行の和が、地域ごとの地域の行と一致する
   - 町丁の行の和が、地区ごとの地区の行と一致する
   原典に秘匿は無いので、和はぴったり合う。地域・地区・町丁の読み違いと、町丁の読み落としで和がずれると落ちる。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地域' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as region_,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district_
    from {{ ref('stats_town_population') }}
),

rows_ as (
    select
        as_of_date,
        row_type,
        case when row_type in ('地域', '地区', '町丁') then region_ end as region,
        case when row_type in ('地区', '町丁') then district_ end as district,
        household_total,
        population_total,
        population_male,
        population_female
    from ordered
),

city as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as city_rows,
        count(*) filter (where row_type = '地域') as region_rows,
        sum(household_total) filter (where row_type = '市') as city_household,
        sum(household_total) filter (where row_type = '地域') as region_household,
        sum(population_total) filter (where row_type = '市') as city_population,
        sum(population_total) filter (where row_type = '地域') as region_population,
        sum(population_male) filter (where row_type = '市') as city_male,
        sum(population_male) filter (where row_type = '地域') as region_male,
        sum(population_female) filter (where row_type = '市') as city_female,
        sum(population_female) filter (where row_type = '地域') as region_female
    from rows_
    group by as_of_date
),

by_region as (
    select
        as_of_date,
        region,
        sum(household_total) filter (where row_type = '地域') as parent_household,
        sum(household_total) filter (where row_type = '地区') as child_household,
        sum(population_total) filter (where row_type = '地域') as parent_population,
        sum(population_total) filter (where row_type = '地区') as child_population,
        sum(population_male) filter (where row_type = '地域') as parent_male,
        sum(population_male) filter (where row_type = '地区') as child_male,
        sum(population_female) filter (where row_type = '地域') as parent_female,
        sum(population_female) filter (where row_type = '地区') as child_female
    from rows_
    where row_type in ('地域', '地区')
    group by as_of_date, region
),

by_district as (
    select
        as_of_date,
        region,
        district,
        sum(household_total) filter (where row_type = '地区') as parent_household,
        sum(household_total) filter (where row_type = '町丁') as child_household,
        sum(population_total) filter (where row_type = '地区') as parent_population,
        sum(population_total) filter (where row_type = '町丁') as child_population,
        sum(population_male) filter (where row_type = '地区') as parent_male,
        sum(population_male) filter (where row_type = '町丁') as child_male,
        sum(population_female) filter (where row_type = '地区') as parent_female,
        sum(population_female) filter (where row_type = '町丁') as child_female
    from rows_
    where row_type in ('地区', '町丁')
    group by as_of_date, region, district
)

select as_of_date, null as region, null as district, 'city rows' as problem
from city
where not (city_rows = 1 or (city_rows = 0 and as_of_date = date '2026-11-30'))
    or region_rows <> 7

union all

select as_of_date, null, null, 'city sum'
from city
where city_rows = 1
    and (
        city_household is distinct from region_household
        or city_population is distinct from region_population
        or city_male is distinct from region_male
        or city_female is distinct from region_female
    )

union all

select as_of_date, region, null, 'region sum'
from by_region
where parent_household is distinct from child_household
    or parent_population is distinct from child_population
    or parent_male is distinct from child_male
    or parent_female is distinct from child_female

union all

select as_of_date, region, district, 'district sum'
from by_district
where district is null
    or parent_household is distinct from child_household
    or parent_population is distinct from child_population
    or parent_male is distinct from child_male
    or parent_female is distinct from child_female
