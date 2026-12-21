-- ひとり親家庭等手当の受給者数
select
    type,
    recipients,
    fiscal_year,
    object_id,
    arcgis_item_id
from {{ ref('stg_welfare_single_parent_allowance_recipients') }}
