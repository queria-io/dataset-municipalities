-- 都民のくらしむき 世帯人員別の家計収支（全世帯）（1行 = 年 × 世帯人員 × 項目）
select
    year,
    size_class,
    item,
    unit,
    value,
    share
from {{ ref('stg_household_budget_by_size') }}
order by year, size_class, item
