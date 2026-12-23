{# 時点 × 町丁、時点 × 行番号が一意で、行番号が 1 から欠けずに並ぶこと。 #}

select as_of_date, row_type, street_address
from {{ ref('stats_town_population') }}
group by as_of_date, row_type, street_address
having count(*) > 1

union all

select as_of_date, null, null
from {{ ref('stats_town_population') }}
group by as_of_date
having count(distinct row_order) <> count(*) or min(row_order) <> 1 or max(row_order) <> count(*)
