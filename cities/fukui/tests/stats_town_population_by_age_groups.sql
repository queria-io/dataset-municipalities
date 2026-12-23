{# 町丁別の年齢別人口で、どの町丁も、総数の行と 0～4歳から 95～99歳・100歳以上の 21 階級がそろっていること。
   年齢階級の名前と下限・上限が対応していること。行の区分は町丁だけ。 #}

select as_of_date, row_order, null as age_group, count(*) as rows_
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having count(*) <> 22
    or count(*) filter (where age_group = '総数') <> 1
    or count(distinct age_from) <> 21
    or max(age_from) <> 100

union all

select as_of_date, row_order, age_group, null
from {{ ref('stats_town_population_by_age') }}
where row_type <> '町丁'
    or (age_group = '総数' and (age_from is not null or age_to is not null))
    or (age_group = '100歳以上' and (age_from is distinct from 100 or age_to is not null))
    or (
        age_group not in ('総数', '100歳以上')
        and (
            age_from is null
            or age_from % 5 <> 0
            or age_to is distinct from age_from + 4
            or age_group <> age_from || '～' || age_to || '歳'
        )
    )
