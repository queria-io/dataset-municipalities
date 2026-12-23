{# 時点 × 町丁 × 年齢階級が一意で、町丁と行番号が 1 対 1 であること。 #}

select as_of_date, street_address, age_group
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, street_address, age_group
having count(*) > 1

union all

select as_of_date, null, null
from {{ ref('stats_town_population_by_age') }}
group by as_of_date
having count(distinct row_order) <> count(distinct street_address)
    or count(distinct (row_order, street_address)) <> count(distinct street_address)
    or min(row_order) <> 1 or max(row_order) <> count(distinct row_order)
