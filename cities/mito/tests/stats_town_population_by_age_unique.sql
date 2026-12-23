{# 時点 × 区分 × 町丁 × 年齢が一意で、町丁（全市を含む）と行番号が 1 対 1 で、行番号が 1 から欠けずに並ぶこと。 #}

select as_of_date, row_type, street_address, age_group
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_type, street_address, age_group
having count(*) > 1

union all

select as_of_date, null, null, null
from {{ ref('stats_town_population_by_age') }}
group by as_of_date
having count(distinct row_order) <> count(distinct (row_type, coalesce(street_address, '')))
    or count(distinct (row_order, row_type, coalesce(street_address, ''))) <> count(distinct row_order)
    or min(row_order) <> 1 or max(row_order) <> count(distinct row_order)
