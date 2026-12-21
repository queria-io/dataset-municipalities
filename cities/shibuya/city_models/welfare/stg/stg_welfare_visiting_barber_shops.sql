-- 渋谷区内の出張・車いす対応の理美容室。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "分類" as category,
    "番号" as number,
    "車ｲｽ" as wheelchair_accessible,
    "出張" as home_visit,
    "店名" as shop_name,
    "地区" as district,
    "町丁目" as chome_name,
    "住所_マップ" as address_for_map,
    "住所" as full_address,
    "緯度" as latitude,
    "経度" as longitude,
    "電話" as phone_number,
    "電話_Original_" as phone_number_original,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_welfare_visiting_barber_shops') }}
