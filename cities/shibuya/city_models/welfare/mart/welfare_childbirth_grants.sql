-- ハッピーマザー出産助成金支給件数・支給額
select
    fiscal_year,
    month,
    division,
    payments,
    payment_amount,
    object_id,
    arcgis_item_id
from {{ ref('stg_welfare_childbirth_grants') }}
