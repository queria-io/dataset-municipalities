{# 都民のくらしむき（第19表、勤労者世帯の世帯主年齢階層別）のステージング。
   値を DECIMAL に型変換する。1,000 以上の金額が「1,038」とカンマ区切りの年報があるので
   カンマを除く。「-」（該当なし）と「...」と空欄は NULL。
   「実収入以外の受取(繰入金を除く)」の括弧は2023年まで半角、2024年から全角なので、全角にそろえる。 #}

select
    cast(report_year as integer) as year,
    age_class,
    replace(replace(item, '(', '（'), ')', '）') as item,
    unit,
    try_cast(replace(nullif(value, ''), ',', '') as decimal(14, 2)) as value,
    try_cast(replace(nullif(share, ''), ',', '') as decimal(8, 2)) as share
from {{ ref('raw_household_budget_workers_by_age') }}
