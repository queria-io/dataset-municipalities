-- 国民健康保険 ウェルネス推進の指標。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年度" as fiscal_year,
    "レコード種別" as record_type,
    "集計単位" as aggregation_unit,
    "属性" as attribute,
    "値" as value,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_nhi_wellness_indicators') }}
