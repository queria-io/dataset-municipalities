-- 都民のくらしむき 年間収入階級別の家計収支（全世帯）（1行 = 年 × 階級 × 項目）
select
    year,
    income_class,
    item,
    unit,
    value,
    share,
    growth_rate
from {{ ref('stg_household_budget_by_income') }}
order by year, income_class, item
