{# 町丁の名前が変わっていないこと。ある時点で無くなって後でまた現れる名前と、直前の時点の名前が無くなると同時に
   直前に無い名前が現れる時点があると落ちる。2017-12-31 は、原典が一部の町を大字の区切りにまとめた時点。 #}

with names as (
    select as_of_date, street_address from {{ ref('stats_town_population') }} where row_type = '町丁'
),

dates as (
    select as_of_date, row_number() over (order by as_of_date) as i
    from (select distinct as_of_date from names)
),

indexed as (
    select d.i, n.* from names as n inner join dates as d on d.as_of_date = n.as_of_date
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
    where p.street_address not in (select street_address from indexed where i = d.i)
),

added as (
    select t.as_of_date, t.street_address
    from indexed as t
    where t.i > 1 and t.street_address not in (select street_address from indexed where i = t.i - 1)
)

select as_of_date, street_address, 'gap' as problem
from gaps

union all

select as_of_date, street_address, 'renamed'
from gone
where as_of_date <> date '2017-12-31' and as_of_date in (select as_of_date from added)

union all

select as_of_date, street_address, 'name'
from names
where street_address is null or street_address = '' or regexp_matches(street_address, '[\s\p{Cc}\p{Co}]')
