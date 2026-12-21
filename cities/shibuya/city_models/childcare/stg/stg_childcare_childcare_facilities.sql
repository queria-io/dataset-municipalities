-- 子育て関連施設一覧＆ひろば。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "全国地方公共団体コード" as local_government_code,
    "分類" as category,
    "施設名" as facility_name,
    "住所" as full_address,
    "住所_方書" as building_name,
    "電話番号" as phone_number,
    "FAX" as fax_number,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_childcare_childcare_facilities') }}
