-- 都民のくらしむき 住居所有形態別の家計収支（全世帯）（1行 = 年 × 住居所有形態 × 項目）
select
    year,
    tenure_class,
    item,
    unit,
    value,
    share
from {{ ref('stg_household_budget_by_tenure') }}
order by year, tenure_class, item
