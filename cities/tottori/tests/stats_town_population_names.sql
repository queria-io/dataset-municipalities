{# 町丁別の世帯数と人口で、町丁と旧市町村の名前が変わっていないこと。
   - ある時点で無くなって後の時点でまた現れる名前があると落ちる（途中の時点の読み落としや名前の取り違え）
   - 同じ旧市町村で、直前の時点の名前が無くなり、同時に直前に無い名前が現れると落ちる（名前の取り違え）
   - 名前が空・空白や制御文字・私用領域の文字を含むと落ちる #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地域' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as branch
    from {{ ref('stats_town_population') }}
),

names as (
    -- 合併より前の町丁は旧鳥取市の町丁
    select distinct as_of_date, coalesce(branch, '旧鳥取市') as branch, street_address
    from ordered
    where row_type <> '市'
),

dates as (
    select as_of_date, row_number() over (order by as_of_date) as i
    from (select distinct as_of_date from names)
),

indexed as (
    select d.i, n.*
    from names as n
    inner join dates as d on d.as_of_date = n.as_of_date
),

gaps as (
    select as_of_date, branch, street_address
    from (
        select *, lead(i) over (partition by branch, street_address order by i) as next_i
        from indexed
    )
    where next_i > i + 1
),

gone as (
    select d.as_of_date, p.branch, p.street_address
    from dates as d
    inner join indexed as p on p.i = d.i - 1
    where not exists (
        select 1 from indexed as t
        where t.i = d.i and t.branch = p.branch and t.street_address = p.street_address
    )
),

added as (
    select t.as_of_date, t.branch, t.street_address
    from indexed as t
    where t.i > 1 and not exists (
        select 1 from indexed as p
        where p.i = t.i - 1 and p.branch = t.branch and p.street_address = t.street_address
    )
)

select as_of_date, branch, street_address, 'gap' as problem
from gaps

union all

select g.as_of_date, g.branch, g.street_address, 'renamed'
from gone as g
where exists (select 1 from added as a where a.as_of_date = g.as_of_date and a.branch = g.branch)

union all

select as_of_date, null, street_address, 'name'
from ordered
where row_type <> '市'
    and (
        street_address is null
        or street_address = ''
        or regexp_matches(street_address, '[\s\p{Cc}\p{Co}\x{3000}]')
    )
