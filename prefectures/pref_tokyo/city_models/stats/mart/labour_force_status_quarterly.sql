-- 東京の労働力 四半期平均の第3表（1行 = 四半期 × 男女 × 区分）。就業者数を自営業主・家族従業者・雇用者に分け、雇用者のうち正規・非正規・パート・アルバイト・常雇の人数（千人）
select
    year,
    quarter,
    sex,
    item,
    value,
    report_year,
    report_quarter
from {{ ref('stg_labour_force_status_quarterly') }}
order by year, quarter, sex, item
