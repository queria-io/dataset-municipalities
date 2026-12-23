{# 町丁と地区の名前が、空でなく、空白・制御文字・私用領域の文字（外字）・異体字セレクタを含まないこと。
   町丁の名前が 1 つの時点だけ別の名前になっていないこと（前後の時点にあるのにその時点だけ無い名前と、
   その時点だけにあって前後に無い名前が同時にあると落ちる）。 #}

with towns as (
    select as_of_date, street_address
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

missing as (
    select d.as_of_date, p.street_address
    from dates as d
    inner join towns as p on p.as_of_date = d.previous_date
    inner join towns as n on n.as_of_date = d.next_date and n.street_address = p.street_address
    where not exists (
        select 1 from towns as t where t.as_of_date = d.as_of_date and t.street_address = p.street_address
    )
),

only_here as (
    select d.as_of_date, t.street_address
    from dates as d
    inner join towns as t on t.as_of_date = d.as_of_date
    where d.previous_date is not null
        and d.next_date is not null
        and not exists (
            select 1 from towns as p where p.as_of_date = d.previous_date and p.street_address = t.street_address
        )
        and not exists (
            select 1 from towns as n where n.as_of_date = d.next_date and n.street_address = t.street_address
        )
)

select m.as_of_date, m.street_address as missing_name, o.street_address as only_name, 'renamed' as problem
from missing as m
inner join only_here as o on o.as_of_date = m.as_of_date

union all

select as_of_date, street_address, null, 'name'
from {{ ref('stats_town_population') }}
where row_type <> '市'
    and (
        street_address is null
        or street_address = ''
        or regexp_matches(street_address, '[\s\p{Cc}\p{Co}\x{3000}\x{FE00}-\x{FE0F}\x{E0100}-\x{E01EF}]')
    )
