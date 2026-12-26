{# 町丁の名前が変わっていないこと。
   - ある時点で無くなって後の時点でまた現れる名前があると落ちる（途中の時点の読み落としや名前の取り違え）
   - 直前の時点の名前が無くなり、同時に直前に無い名前が現れると落ちる（名前の取り違え）
   - 名前が空・空白や制御文字・私用領域の文字を含むと落ちる
   - 年齢別の表の町丁が、町丁別の世帯数と人口に無いと落ちる（外字の名前の対応の誤り） #}

with names as (
    select as_of_date, street_address
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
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
    select as_of_date, street_address
    from (select *, lead(i) over (partition by street_address order by i) as next_i from indexed)
    where next_i > i + 1
),

gone as (
    select d.as_of_date, p.street_address
    from dates as d
    inner join indexed as p on p.i = d.i - 1
    where not exists (select 1 from indexed as t where t.i = d.i and t.street_address = p.street_address)
),

added as (
    select t.as_of_date, t.street_address
    from indexed as t
    where t.i > 1
        and not exists (select 1 from indexed as p where p.i = t.i - 1 and p.street_address = t.street_address)
)

select as_of_date, street_address, 'gap' as problem
from gaps

union all

select g.as_of_date, g.street_address, 'renamed'
from gone as g
where exists (select 1 from added as a where a.as_of_date = g.as_of_date)

union all

select as_of_date, street_address, 'name'
from names
where street_address is null
    or street_address = ''
    or regexp_matches(street_address, '[\s\p{Cc}\p{Co}\x{3000}]')

union all

select as_of_date, street_address, 'age_only'
from {{ ref('stats_town_population_by_age') }}
where row_type = '町丁'
    and age_group = '総数'
    and street_address not in (select street_address from names)
