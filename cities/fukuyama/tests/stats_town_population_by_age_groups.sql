{# 町丁別の年齢別人口で、どの行（市・町丁・その他）も、総数の行と、0～4歳から 105～109歳の 5 歳階級と 110歳以上の
   23 階級がすべてそろっていて、年齢階級の名前と年齢の下限・上限が対応していること。 #}

with expected as (
    select '総数' as age_group, cast(null as integer) as age_from, cast(null as integer) as age_to
    union all
    select (low * 5) || '～' || (low * 5 + 4) || '歳', low * 5, low * 5 + 4
    from range(0, 22) as r(low)
    union all
    select '110歳以上', 110, null
),

by_row as (
    select as_of_date, row_order, count(*) as rows_, count(distinct age_group) as groups_
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, row_order
)

select as_of_date, row_order, null as age_group
from by_row
where rows_ <> 24 or groups_ <> 24

union all

select a.as_of_date, a.row_order, a.age_group
from {{ ref('stats_town_population_by_age') }} as a
where not exists (
    select 1 from expected as e
    where e.age_group = a.age_group
        and e.age_from is not distinct from a.age_from
        and e.age_to is not distinct from a.age_to
)
