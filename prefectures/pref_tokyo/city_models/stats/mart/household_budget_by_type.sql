-- 都民のくらしむき 世帯類型別の家計収支（全世帯）（1行 = 年 × 世帯類型 × 項目）
select
    year,
    household_type,
    item,
    unit,
    value,
    share
from {{ ref('stg_household_budget_by_type') }}
order by year, household_type, item
