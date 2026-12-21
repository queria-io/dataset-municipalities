-- 放置自転車集積場と駐輪場の対応表。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "施設名_データ" as facility_name_in_data,
    "施設名" as facility_name,
    "運営会社" as operator,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_abandoned_bicycle_storage_parking') }}
