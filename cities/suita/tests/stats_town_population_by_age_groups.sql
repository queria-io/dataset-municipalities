{# 町丁別の年齢別人口で、どの行（市内全域・町丁）も、総数の行と、0～4歳〜85～89歳・90歳以上の 19 階級がすべてそろっていること。
   年齢階級の名前と年齢の下限・上限が対応していること（総数は下限・上限とも NULL、90歳以上は下限 90・上限 NULL、
   それ以外は「N～M歳」で下限 N、上限 N + 4）。年齢の行の読み落としや、年齢の取り違えで落ちる。 #}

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
where rows_ <> 20
    or totals <> 1
    or distinct_ages <> 19
    or max_age <> 90

union all

select as_of_date, row_order, age_group, null, null, null, age_from
from {{ ref('stats_town_population_by_age') }}
where (age_group = '総数' and (age_from is not null or age_to is not null))
    or (age_group = '90歳以上' and (age_from is distinct from 90 or age_to is not null))
    or (
        age_group not in ('総数', '90歳以上')
        and (age_from is null or age_group <> age_from || '～' || age_to || '歳' or age_to is distinct from age_from + 4)
    )
