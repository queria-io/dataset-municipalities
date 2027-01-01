-- 都民のくらしむき 世帯主年齢階層別の家計収支（勤労者世帯）（1行 = 年 × 階層 × 項目）
select
    year,
    age_class,
    item,
    unit,
    value,
    share
from {{ ref('stg_household_budget_workers_by_age') }}
order by year, age_class, item
