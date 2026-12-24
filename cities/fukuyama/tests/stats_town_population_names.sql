{# 町丁別の世帯数と人口で、直前の時点に 200 人以上いた町丁の名前が無くならないこと（名前の取り違えや読み落とし）。
   原典は、人口が少ない町丁の行をまとめたり無くしたりする。
   区域の名前を「・」でつないだ行が次の時点に現れ、「・」で区切った名前のどれかが無くなった町丁の名前かその末尾と一致し、
   人口の差が 1 割以内のときは、まとめた行とみなす。
   名前が空・空白や制御文字・私用領域の文字を含むと落ちる。 #}

with dates as (
    select as_of_date, lead(as_of_date) over (order by as_of_date) as next_date
    from (select distinct as_of_date from {{ ref('stats_town_population') }})
)

select d.next_date as as_of_date, p.street_address, 'gone' as problem
from {{ ref('stats_town_population') }} as p
inner join dates as d on d.as_of_date = p.as_of_date
where d.next_date is not null
    and p.row_type = '町丁'
    and p.population_total >= 200
    and not exists (
        select 1 from {{ ref('stats_town_population') }} as t
        where t.as_of_date = d.next_date and t.street_address = p.street_address
    )
    and not exists (
        select 1 from {{ ref('stats_town_population') }} as c
        where c.as_of_date = d.next_date
            and contains(c.street_address, '・')
            and abs(c.population_total - p.population_total) <= p.population_total * 0.1
            and exists (
                select 1 from unnest(string_split(c.street_address, '・')) as u(part)
                where u.part <> '' and ends_with(p.street_address, u.part)
            )
            and not exists (
                select 1 from {{ ref('stats_town_population') }} as b
                where b.as_of_date = d.as_of_date and b.street_address = c.street_address
            )
    )

union all

select as_of_date, street_address, 'name'
from {{ ref('stats_town_population') }}
where row_type <> '市'
    and (
        street_address is null
        or street_address = ''
        or regexp_matches(street_address, '[\s\p{Cc}\p{Co}\x{3000}]')
    )
