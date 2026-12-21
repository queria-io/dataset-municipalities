-- オープンデータ一覧
select
    file_id,
    local_government_code,
    dataset_title,
    dataset_summary,
    dataset_keywords,
    dataset_shibuya_category,
    dataset_standard_category,
    dataset_updated_on,
    dataset_period,
    dataset_updated_at,
    dataset_update_frequency,
    dataset_url,
    file_download_url,
    file_format,
    file_license,
    file_has_api,
    object_id,
    arcgis_item_id
from {{ ref('stg_catalog_open_data_list') }}
