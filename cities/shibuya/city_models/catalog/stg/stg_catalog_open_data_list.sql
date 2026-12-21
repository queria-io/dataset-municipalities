-- オープンデータ一覧。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "ファイル_ID" as file_id,
    "全国地方公共団体コード" as local_government_code,
    "データセット_タイトル" as dataset_title,
    "データセット_概要" as dataset_summary,
    "データセット_キーワード" as dataset_keywords,
    "データセット_分類_渋谷カテゴリ" as dataset_shibuya_category,
    "データセット_分類_自治体標準ODS" as dataset_standard_category,
    "データセット_最終更新日" as dataset_updated_on,
    "データセット_対象期間" as dataset_period,
    "データセット_最終更新日時" as dataset_updated_at,
    "データセット_更新頻度" as dataset_update_frequency,
    "データセット_URL" as dataset_url,
    "ファイル_ダウンロードURL" as file_download_url,
    "ファイル_形式" as file_format,
    "ファイル_ライセンス" as file_license,
    "ファイル_API対応有無" as file_has_api,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_catalog_open_data_list') }}
