{# 町丁別の年齢別人口で、どの行のまとまりも総数と年齢の区分がすべてそろい、区分の名前と下限・上限が対応すること。
   2024 年までは 1 歳ごと（0歳〜99歳と 100歳以上）、2025 年からは 5 歳階級（0-4歳〜80-84歳と 85歳以上）。 #}

with rows_ as (
    select
        *,
        as_of_date < date '2025-01-01' as single,
        case
            when age_group = '総数' then age_from is null and age_to is null
            when as_of_date < date '2025-01-01' and age_group = '100歳以上' then age_from = 100 and age_to is null
            when as_of_date < date '2025-01-01' then age_group = age_from || '歳' and age_to = age_from and age_from between 0 and 99
            when age_group = '85歳以上' then age_from = 85 and age_to is null
            else age_group = age_from || '-' || age_to || '歳' and age_to = age_from + 4 and age_from % 5 = 0 and age_from between 0 and 80
        end as labelled
    from {{ ref('stats_town_population_by_age') }}
)

select as_of_date, row_order, count(*) as n
from rows_
group by as_of_date, row_order, single
having count(*) <> (case when single then 102 else 19 end)
    or count(distinct age_group) <> count(*)
    or count(*) filter (where age_group = '総数') <> 1
    or count(*) filter (where labelled is not true) > 0
