{# 町丁別の年齢別人口で、どの行（市・地区・小地区・町丁）も、総数の行と年齢階級がすべてそろっていて、
   年齢階級の名前と年齢の下限・上限が対応していること。年齢階級は時点ごとに、75歳以上までの 16 階級か、
   100歳以上までの 21 階級のどちらか 1 つ。年齢の行の読み落としや、年齢の取り違えで落ちる。 #}

with expected as (
    select top, '総数' as age_group, cast(null as integer) as age_from, cast(null as integer) as age_to
    from (values (75), (100)) as v(top)

    union all

    select top, (low * 5) || '～' || (low * 5 + 4) || '歳', low * 5, low * 5 + 4
    from (values (75), (100)) as v(top)
    cross join range(0, 20) as r(low)
    where low * 5 < top

    union all

    select top, top || '歳以上', top, null
    from (values (75), (100)) as v(top)
),

sets as (
    select top, count(*) as n from expected group by top
),

tops as (
    select as_of_date, max(age_from) as top
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date
),

by_row as (
    select as_of_date, row_order, count(*) as rows_, count(distinct age_group) as groups_
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, row_order
)

select b.as_of_date, b.row_order, null as age_group
from by_row as b
inner join tops as t on t.as_of_date = b.as_of_date
left join sets as s on s.top = t.top
where b.rows_ is distinct from s.n or b.groups_ is distinct from s.n

union all

select a.as_of_date, a.row_order, a.age_group
from {{ ref('stats_town_population_by_age') }} as a
inner join tops as t on t.as_of_date = a.as_of_date
where not exists (
    select 1 from expected as e
    where e.top = t.top
        and e.age_group = a.age_group
        and e.age_from is not distinct from a.age_from
        and e.age_to is not distinct from a.age_to
)
