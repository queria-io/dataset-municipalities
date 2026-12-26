{# 町丁別の世帯数と人口で、町丁の名前が 1 つの時点だけ別の名前になっていないこと。
   前後の時点（最初と最新の時点は隣の時点）にあるのにその時点だけ無い名前と、その時点だけにある名前が同時にあると落ちる。
   名前が空のとき、空白・脚注の印・制御文字・私用領域の文字を含むときも落ちる。 #}

with towns as (
    select distinct as_of_date, street_address
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
),

dates as (
    select
        as_of_date,
        lag(as_of_date) over (order by as_of_date) as previous_date,
        lead(as_of_date) over (order by as_of_date) as next_date
    from (select distinct as_of_date from towns)
),

neighbors as (
    select
        as_of_date,
        coalesce(previous_date, next_date) as previous_date,
        coalesce(next_date, previous_date) as next_date
    from dates
),

missing as (
    select d.as_of_date, p.street_address
    from neighbors as d
    inner join towns as p on p.as_of_date = d.previous_date
    inner join towns as n on n.as_of_date = d.next_date and n.street_address = p.street_address
    where not exists (
        select 1 from towns as t
        where t.as_of_date = d.as_of_date and t.street_address = p.street_address
    )
),

only_here as (
    select t.as_of_date, t.street_address
    from neighbors as d
    inner join towns as t on t.as_of_date = d.as_of_date
    where not exists (
            select 1 from towns as p
            where p.as_of_date = d.previous_date and p.street_address = t.street_address
        )
        and not exists (
            select 1 from towns as n
            where n.as_of_date = d.next_date and n.street_address = t.street_address
        )
)

select m.as_of_date, m.street_address as missing_name, o.street_address as only_name
from missing as m
inner join only_here as o on o.as_of_date = m.as_of_date

union all

select as_of_date, street_address, null
from {{ ref('stats_town_population') }}
where row_type <> '市'
    and (
        street_address is null
        or street_address = ''
        or regexp_matches(street_address, '[\s\p{Cc}\p{Co}\x{3000}※①-⑳]')
    )
