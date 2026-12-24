{# 町丁別の年齢別人口で、どの町丁も総数と 5 歳階級（0-4歳〜80-84歳と 85歳以上）がすべてそろい、
   区分の名前と下限・上限が対応すること。 #}

with rows_ as (
    select
        *,
        case
            when age_group = '総数' then age_from is null and age_to is null
            when age_group = '85歳以上' then age_from = 85 and age_to is null
            else age_group = age_from || '-' || age_to || '歳' and age_to = age_from + 4 and age_from % 5 = 0 and age_from between 0 and 80
        end as labelled
    from {{ ref('stats_town_population_by_age') }}
)

select as_of_date, row_order, count(*) as n
from rows_
group by as_of_date, row_order
having count(*) <> 19
    or count(distinct age_group) <> count(*)
    or count(*) filter (where age_group = '総数') <> 1
    or count(*) filter (where labelled is not true) > 0
