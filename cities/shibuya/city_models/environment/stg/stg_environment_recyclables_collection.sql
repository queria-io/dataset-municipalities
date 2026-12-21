-- 資源回収量。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "全国地方公共団体コード" as local_government_code,
    "年" as year,
    "月" as month,
    "年度_西暦" as fiscal_year,
    "資源種類" as recyclable_type,
    "資源回収量_kg" as recyclables_kg,
    "備考" as notes,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_environment_recyclables_collection') }}
