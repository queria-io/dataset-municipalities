{# 町丁字別の年齢別人口で、どの町丁字の行も、総数の行と、0歳〜99歳と 100歳以上の 101 階級がすべてそろっていること。
   年齢階級の名前と年齢の下限・上限が対応していること（総数は下限・上限とも NULL、100歳以上は下限 100・上限 NULL、
   それ以外は「N歳」で下限と上限が N）。年齢の行の読み落としや、年齢の取り違えで落ちる。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        count(*) as rows_,
        count(*) filter (where age_group = '総数') as totals,
        count(distinct age_from) as distinct_ages,
        max(age_from) as max_age
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, row_order
)

select as_of_date, row_order, null as age_group, rows_, totals, distinct_ages, max_age
from by_row
where rows_ <> 102
    or totals <> 1
    or distinct_ages <> 101
    or max_age <> 100

union all

select as_of_date, row_order, age_group, null, null, null, age_from
from {{ ref('stats_town_population_by_age') }}
where (age_group = '総数' and (age_from is not null or age_to is not null))
    or (age_group = '100歳以上' and (age_from is distinct from 100 or age_to is not null))
    or (
        age_group not in ('総数', '100歳以上')
        and (age_from is null or age_group <> age_from || '歳' or age_to is distinct from age_from)
    )
