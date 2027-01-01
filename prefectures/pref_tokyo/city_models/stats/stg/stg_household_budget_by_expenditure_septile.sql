{# 都民のくらしむき（生計支出7分位階層別。2012年からは第2表、2011年までは第3表）のステージング。
   値を DECIMAL に型変換する。1,000 以上の金額が「1,038」とカンマ区切りの年報があるので
   カンマを除く。「-」（該当なし）と「...」と空欄は NULL。 #}

select
    cast(report_year as integer) as year,
    expenditure_septile,
    item,
    unit,
    try_cast(replace(nullif(value, ''), ',', '') as decimal(14, 2)) as value,
    try_cast(replace(nullif(share, ''), ',', '') as decimal(8, 2)) as share,
    try_cast(replace(nullif(growth_rate, ''), ',', '') as decimal(8, 2)) as growth_rate
from {{ ref('raw_household_budget_by_expenditure_septile') }}
