-- ネウボラ利用状況
select
    division,
    category,
    fiscal_year,
    month,
    count,
    object_id,
    arcgis_item_id
from {{ ref('stg_childcare_neuvola_usage') }}
