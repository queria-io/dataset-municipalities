-- 帰宅困難者受入施設一覧。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "全国地方公共団体コード" as local_government_code,
    "No" as row_number,
    "名称" as name,
    "名称_カナ" as name_kana,
    "名称_英字" as name_en,
    "所在地_全国地方公共団体コード" as address_local_government_code,
    "所在地_連結表記" as full_address,
    "所在地_都道府県" as prefecture,
    "所在地_市区町村" as city,
    "所在地_町字" as street_address,
    "所在地_番地以下" as city_block,
    "建物名等_方書_" as building_name,
    "緯度" as latitude,
    "経度" as longitude,
    "指定年度" as designated_fiscal_year,
    "備考" as notes,
    "ObjectId" as object_id,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_disaster_prevention_stranded_commuter_facilities') }}
