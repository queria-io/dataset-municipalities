-- 政策別の歳出決算額
select
    local_government_code,
    fiscal_year,
    fiscal_year_japanese,
    policy_area_code,
    policy_area,
    measure_code,
    policy,
    measure_category,
    account_type,
    settled_amount_thousand_yen,
    settled_amount_yen,
    main_projects,
    object_id,
    arcgis_item_id
from {{ ref('stg_finance_expenditure_by_policy') }}
