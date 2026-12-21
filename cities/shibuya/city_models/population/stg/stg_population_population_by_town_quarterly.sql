-- 渋谷区の人口（町丁目・住民種別・年齢幅・性別・四半期ごと）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "データ年月" as data_month,
    "全国地方公共団体コード" as local_government_code,
    "都道府県" as prefecture,
    "市区町村" as city,
    "町丁目" as chome_name,
    "町丁目コード" as chome_code,
    "住民種別" as resident_type,
    "年齢幅" as age_range,
    "人口_合計" as population_total,
    "人口_女性" as population_female,
    "人口_男性" as population_male,
    "人口_その他の性別" as population_other_sex,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_population_population_by_town_quarterly') }}
