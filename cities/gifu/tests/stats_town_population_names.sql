{# 町丁別の世帯数と人口で、町丁の名前が 1 つの時点だけ別の名前になっていないこと。
   同じ地区で、前後の時点にあるのにその時点だけ無い名前と、その時点だけにあって前後に無い名前が同時にあると落ちる（1 つの時点だけの名前の取り違え）。
   早田地区の「鷺山」と「鷺山(向井町)」は同じ町丁とする。
   地区の名前が一部の時点にしか無いときも落ちる。
   名前が空・空白や制御文字・私用領域の文字を含むときも落ちる。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
),

towns as (
    select distinct
        as_of_date,
        district,
        -- 早田地区の「鷺山(向井町)」は、時点によって原典が「鷺山」とだけ書く
        case when district = '早田' and street_address = '鷺山(向井町)' then '鷺山' else street_address end as street_address
    from ordered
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
    select d.as_of_date, p.district, p.street_address
    from dates as d
    inner join towns as p on p.as_of_date = d.previous_date
    inner join towns as n
        on n.as_of_date = d.next_date and n.district = p.district and n.street_address = p.street_address
    where not exists (
        select 1 from towns as t
        where t.as_of_date = d.as_of_date and t.district = p.district and t.street_address = p.street_address
    )
),

only_here as (
    select d.as_of_date, t.district, t.street_address
    from dates as d
    inner join towns as t on t.as_of_date = d.as_of_date
    where d.previous_date is not null
        and d.next_date is not null
        and not exists (
            select 1 from towns as p
            where p.as_of_date = d.previous_date and p.district = t.district and p.street_address = t.street_address
        )
        and not exists (
            select 1 from towns as n
            where n.as_of_date = d.next_date and n.district = t.district and n.street_address = t.street_address
        )
)

select m.as_of_date, m.district, m.street_address as missing_name, o.street_address as only_name, 'renamed' as problem
from missing as m
inner join only_here as o on o.as_of_date = m.as_of_date and o.district = m.district

union all

select as_of_date, null, street_address, null, 'name'
from ordered
where row_type <> '市'
    and (
        street_address is null
        or street_address = ''
        or regexp_matches(street_address, '[\s\p{Cc}\p{Co}\x{3000}]')
    )

union all

-- 地区の名前は、すべての時点で同じ
select null, null, street_address, null, 'district name'
from ordered
where row_type = '地区'
group by street_address
having count(distinct as_of_date) <> (select count(distinct as_of_date) from ordered)
