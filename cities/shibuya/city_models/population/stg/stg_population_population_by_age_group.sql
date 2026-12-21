-- 渋谷区の人口（年齢生産区分別）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "データ年月" as data_month,
    "全国地方公共団体コード" as local_government_code,
    "都道府県" as prefecture,
    "市区町村" as city,
    "地域名" as area_name,
    "住民種別" as resident_type,
    "年齢_3区分" as age_group_3,
    "人口_合計" as population_total,
    "人口_男性" as population_male,
    "人口_女性" as population_female,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_population_population_by_age_group') }}
