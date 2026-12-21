-- オープンデータ関連リンク集
select
    row_number,
    tags,
    dataset_title,
    summary,
    publisher,
    url,
    notes,
    feature_id,
    arcgis_item_id
from {{ ref('stg_catalog_open_data_links') }}
