-- 都民のくらしむき 職能形態別の家計収支（全世帯）（1行 = 年 × 職能形態 × 項目）
select
    year,
    occupation_class,
    item,
    unit,
    value,
    share
from {{ ref('stg_household_budget_by_occupation') }}
order by year, occupation_class, item
