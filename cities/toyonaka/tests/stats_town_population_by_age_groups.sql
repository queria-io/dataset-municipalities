{# 町丁目別の年齢別人口で、どの行（市・町丁目）も総数、0歳〜99歳、100歳以上の 102 行がそろい、
   年齢の名前と下限・上限が対応していること。 #}

with by_row as (
    select as_of_date, row_order, count(*) as rows_, count(distinct age_group) as groups_
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, row_order
)

select as_of_date, row_order, null as age_group
from by_row
where rows_ <> 102 or groups_ <> 102

union all

select as_of_date, row_order, age_group
from {{ ref('stats_town_population_by_age') }}
where not coalesce(
    case
        when age_group = '総数' then age_from is null and age_to is null
        when age_group = '100歳以上' then age_from = 100 and age_to is null
        else age_from between 0 and 99 and age_to = age_from and age_group = age_from || '歳'
    end, false)
