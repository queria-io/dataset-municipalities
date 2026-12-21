-- SHIBUYA OPEN DATA のアイテムと、取り込んだテーブル
select
    item_id,
    title,
    item_type,
    schema_name,
    table_name,
    view_of,
    skip_reason,
    service_url,
    item_url,
    modified_at,
    retrieved_at
from {{ ref('stg_meta_arcgis_items') }}
