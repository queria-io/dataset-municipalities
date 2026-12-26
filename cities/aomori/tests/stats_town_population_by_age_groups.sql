{# 町丁別の年齢別人口で、どの町丁も、総数の行と、0～4歳から 95～99歳の 5 歳階級と 100歳以上の
   21 階級がすべてそろっていて、年齢階級の名前と年齢の下限・上限が対応していること。男女別の値は無いこと。 #}

with expected as (
    select '総数' as age_group, cast(null as integer) as age_from, cast(null as integer) as age_to
    union all
    select (low * 5) || '～' || (low * 5 + 4) || '歳', low * 5, low * 5 + 4
    from range(0, 20) as r(low)
    union all
    select '100歳以上', 100, null
),

by_row as (
    select as_of_date, row_order, count(*) as rows_, count(distinct age_group) as groups_
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, row_order
)

select as_of_date, row_order, null as age_group
from by_row
where rows_ <> 22 or groups_ <> 22

union all

select a.as_of_date, a.row_order, a.age_group
from {{ ref('stats_town_population_by_age') }} as a
where a.population_total is null
    or a.population_male is not null
    or a.population_female is not null
    or not exists (
        select 1 from expected as e
        where e.age_group = a.age_group
            and e.age_from is not distinct from a.age_from
            and e.age_to is not distinct from a.age_to
    )
