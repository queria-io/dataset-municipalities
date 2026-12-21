-- オープンデータ関連リンク集。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "No_" as row_number,
    "タグ" as tags,
    "データセットタイトル" as dataset_title,
    "概要" as summary,
    "公開元" as publisher,
    "URL" as url,
    "備考" as notes,
    "FID" as feature_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_catalog_open_data_links') }}
