-- 渋谷区の世帯数（町丁目・住民種別・四半期ごと）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "データ年月" as data_month,
    "全国地方公共団体コード" as local_government_code,
    "都道府県" as prefecture,
    "市区町村" as city,
    "町丁目" as chome_name,
    "町丁目コード" as chome_code,
    "世帯数_合計" as households_total,
    "世帯数_外国" as households_foreign,
    "世帯数_日本" as households_japanese,
    "世帯数_複国" as households_mixed_nationality,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_population_households_by_town_quarterly') }}
