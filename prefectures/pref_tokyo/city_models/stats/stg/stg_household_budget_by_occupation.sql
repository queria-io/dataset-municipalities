{# 都民のくらしむき（第9表、職能形態別）のステージング。
   値を DECIMAL に型変換する。1,000 以上の金額が「1,038」とカンマ区切りの年報があるので
   カンマを除く。「-」（該当なし）と「...」と空欄は NULL。 #}

select
    cast(report_year as integer) as year,
    occupation_class,
    item,
    unit,
    try_cast(replace(nullif(value, ''), ',', '') as decimal(14, 2)) as value,
    try_cast(replace(nullif(share, ''), ',', '') as decimal(8, 2)) as share
from {{ ref('raw_household_budget_by_occupation') }}
