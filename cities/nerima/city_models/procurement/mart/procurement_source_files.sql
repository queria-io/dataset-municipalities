{{ config(alias='source_files') }}

-- 調達情報の取得結果（1行=1リソース）
select
    package_name,
    org_name,
    kind,
    category,
    period_label,
    resource_name,
    url,
    status,
    reason,
    rows,
    retrieved_at
from {{ ref('stg_procurement_source_files') }}
