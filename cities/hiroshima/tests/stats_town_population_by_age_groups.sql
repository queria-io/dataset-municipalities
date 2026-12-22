{# 町丁目別の年齢別人口で、どの町丁目も、その時点にある年齢階級（2022 年 12 月末までは 0歳〜99歳と 100歳以上の 101 階級、
   2023 年 12 月末から 0歳〜104歳と 105歳以上の 106 階級）がすべてそろっていること。年齢の行の読み落としで落ちる。
   人口の表と同じ時点がない時点（2003 年 3 月末、2003 年 12 月末、2004 年 12 月末、最新の時点）の行の読み落としも、これで見つかる。 #}

with by_town as (
    select as_of_date, row_order, count(*) as ages, count(distinct age_from) as distinct_ages, max(age_from) as max_age
    from {{ ref('town_population_by_age') }}
    group by as_of_date, row_order
)

select *
from by_town
where ages <> max_age + 1
    or distinct_ages <> ages
