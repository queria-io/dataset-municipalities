{# 町丁別の年齢別人口で、どの行（市・町丁）も、総数の行と、0歳から 99歳の各歳と 100歳以上の
   102 行がすべてそろっていて、年齢の名前と年齢の下限・上限が対応していること。 #}

with expected as (
    select '総数' as age_group, cast(null as integer) as age_from, cast(null as integer) as age_to
    union all
    select age || '歳', age, age
    from range(0, 100) as r(age)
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
where rows_ <> 102 or groups_ <> 102

union all

select a.as_of_date, a.row_order, a.age_group
from {{ ref('stats_town_population_by_age') }} as a
where not exists (
    select 1 from expected as e
    where e.age_group = a.age_group
        and e.age_from is not distinct from a.age_from
        and e.age_to is not distinct from a.age_to
)
