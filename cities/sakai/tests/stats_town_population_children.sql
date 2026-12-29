{# 町丁別の世帯数と人口で、丁目に分けた町の合計の行（row_type = '町丁目'で、次の行が丁目の行）と、その町の丁目の行（row_type = '丁目'。
   合計の行の直後から続く）について、次のこと。
   - 丁目の行は、同じ区の直前の町丁目の行（合計の行）に続いていて、名前がその町の名前で始まる
   - 丁目の行の和（世帯数・人口・男・女のそれぞれ）が合計の行と一致する（差は 0）
   丁目の行の読み落としや、別の町の丁目の混入で落ちる。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '町丁目' then row_order end ignore nulls)
            over (partition by as_of_date, city_code order by row_order rows between unbounded preceding and current row) as parent_order
    from {{ ref('stats_town_population') }}
    where row_type <> '区'
),

parents as (
    select * from ordered where row_type = '町丁目'
),

children as (
    select
        as_of_date,
        city_code,
        parent_order,
        count(*) as n,
        sum(household_total) as household_total,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from ordered
    where row_type = '丁目'
    group by as_of_date, city_code, parent_order
)

select o.as_of_date, o.city_code, o.row_order, o.street_address, 'orphan child' as problem
from ordered as o
where o.row_type = '丁目'
    and (
        o.parent_order is null
        or not exists (
            select 1 from parents as p
            where p.as_of_date = o.as_of_date and p.city_code = o.city_code
                and p.row_order = o.parent_order and starts_with(o.street_address, p.street_address)
        )
    )

union all

select p.as_of_date, p.city_code, p.row_order, p.street_address, 'sum differs' as problem
from parents as p
inner join children as c
    on c.as_of_date = p.as_of_date
    and c.city_code = p.city_code
    and c.parent_order = p.row_order
where c.household_total is distinct from p.household_total
    or c.population_total is distinct from p.population_total
    or c.population_male is distinct from p.population_male
    or c.population_female is distinct from p.population_female
