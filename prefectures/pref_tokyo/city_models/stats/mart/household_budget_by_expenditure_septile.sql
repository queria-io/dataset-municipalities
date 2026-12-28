-- 都民のくらしむき 生計支出7分位階層別の家計収支（全世帯）（1行 = 年 × 7分位階層 × 項目）
select
    year,
    expenditure_septile,
    item,
    unit,
    value,
    share,
    growth_rate
from {{ ref('stg_household_budget_by_expenditure_septile') }}
order by year, expenditure_septile, item
