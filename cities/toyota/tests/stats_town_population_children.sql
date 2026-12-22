{# 町丁字別の世帯数と人口で、町の行（row_type = '町'）の直後に続く、丁目・字・町名のみの行（row_type = '丁目'・'字'・'町名のみ'）について、次のこと。
   - 丁目・字・町名のみの行は、直前の町の行に続いていて、名前がその町の名前で始まる
   - 行の区分が名前と合う（丁目は「N丁目」で終わる名前、町名のみは「町名(町名のみ)」、字はそれ以外）
   - 丁目・字・町名のみの行の和（世帯数・人口・男・女のそれぞれ）が町の行と一致する（差は 0）
   丁目・字の行の読み落としや、別の町の行の混入で落ちる。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '町' then row_order end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as parent_order
    from {{ ref('stats_town_population') }}
    where row_type not in ('市', '地区')
),

parents as (
    select * from ordered where row_type = '町'
),

children as (
    select
        as_of_date,
        parent_order,
        count(*) as n,
        count(*) filter (where row_type = '町名のみ') as town_only,
        sum(household_total) as household_total,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from ordered
    where row_type <> '町'
    group by as_of_date, parent_order
)

select o.as_of_date, o.row_order, o.street_address, 'orphan child' as problem
from ordered as o
where o.row_type <> '町'
    and (
        o.parent_order is null
        or not exists (
            select 1 from parents as p
            where p.as_of_date = o.as_of_date
                and p.row_order = o.parent_order
                and starts_with(o.street_address, p.street_address)
        )
    )

union all

select as_of_date, row_order, street_address, 'row type' as problem
from ordered
where (row_type = '丁目' and not regexp_matches(street_address, '[0-9]+丁目$'))
    or (row_type = '字' and (regexp_matches(street_address, '[0-9]+丁目$') or ends_with(street_address, '(町名のみ)')))
    or (row_type = '町名のみ' and not ends_with(street_address, '(町名のみ)'))

union all

select p.as_of_date, p.row_order, p.street_address, 'sum differs' as problem
from parents as p
inner join children as c
    on c.as_of_date = p.as_of_date
    and c.parent_order = p.row_order
where c.household_total is distinct from p.household_total
    or c.population_total is distinct from p.population_total
    or c.population_male is distinct from p.population_male
    or c.population_female is distinct from p.population_female
    or c.town_only > 1
    or c.n = c.town_only

union all

-- 町名のみの行の名前が、直前の町の名前に「(町名のみ)」を付けたものであること
select o.as_of_date, o.row_order, o.street_address, 'town only name' as problem
from ordered as o
inner join parents as p
    on p.as_of_date = o.as_of_date
    and p.row_order = o.parent_order
where o.row_type = '町名のみ'
    and o.street_address <> p.street_address || '(町名のみ)'
