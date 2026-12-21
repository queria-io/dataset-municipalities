-- 渋谷区で発生した刑法犯数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "データ年" as data_year,
    "市区町村" as city,
    "町丁目" as chome_name,
    "刑法犯種別" as offense_type,
    "手口" as modus_operandi,
    "刑法犯数" as offenses,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_public_safety_criminal_offenses') }}
