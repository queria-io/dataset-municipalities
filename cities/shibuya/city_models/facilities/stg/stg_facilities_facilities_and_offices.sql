-- 渋谷区の施設・事業所。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "全国地方公共団体コード" as local_government_code,
    "地方公共団体名" as city_and_county,
    "事業所名" as office_name,
    "住所" as full_address,
    "経度" as longitude,
    "緯度" as latitude,
    "電話番号" as phone_number,
    "利用可能時間特記事項" as available_hours_notes,
    "サービスの種類" as service_type,
    "地区名" as district,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_facilities_facilities_and_offices') }}
