{# 町丁と地域の名前が変わっていないこと。原典は人口が 0 の町丁を載せない時点があるので、次のものを見る。
   - 人口がある状態で無くなった名前が、後の時点でまた現れると落ちる（途中の時点の読み落とし）
   - 同じ地域で、直前の時点の名前が無くなり、同時に直前に無い名前が現れ、どちらにも人口があると落ちる（名前の取り違え）
   - 名前が空・空白や制御文字・私用領域の文字を含むと落ちる #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地域' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as area
    from {{ ref('stats_town_population') }}
),

dates as (
    select as_of_date, row_number() over (order by as_of_date) as i
    from (select distinct as_of_date from ordered)
),

indexed as (
    select d.i, o.as_of_date, o.area, o.row_type, o.street_address, o.population_total
    from ordered as o
    inner join dates as d on d.as_of_date = o.as_of_date
    where o.row_type <> '市'
),

gaps as (
    select as_of_date, area, street_address
    from (
        select *, lead(i) over (partition by row_type, area, street_address order by i) as next_i
        from indexed
    )
    where next_i > i + 1 and population_total <> 0
),

gone as (
    select d.as_of_date, p.area
    from dates as d
    inner join indexed as p on p.i = d.i - 1
    where p.population_total <> 0
        and not exists (
            select 1 from indexed as t
            where t.i = d.i and t.area = p.area and t.street_address = p.street_address
        )
),

added as (
    select t.as_of_date, t.area, t.street_address
    from indexed as t
    where t.i > 1
        and t.population_total <> 0
        and not exists (
            select 1 from indexed as p
            where p.i = t.i - 1 and p.area = t.area and p.street_address = t.street_address
        )
)

select as_of_date, area, street_address, 'gap' as problem
from gaps

union all

select a.as_of_date, a.area, a.street_address, 'renamed'
from added as a
where exists (select 1 from gone as g where g.as_of_date = a.as_of_date and g.area = a.area)

union all

select as_of_date, null, street_address, 'name'
from ordered
where row_type <> '市'
    and (
        street_address is null
        or street_address = ''
        or regexp_matches(street_address, '[\s\p{Cc}\p{Co}\x{3000}]')
    )
