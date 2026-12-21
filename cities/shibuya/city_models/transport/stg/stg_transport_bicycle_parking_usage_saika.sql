-- 駐輪場の入出庫台数記録（サイカパーキング運営の駐輪場）。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年度" as fiscal_year,
    make_timestamp("データ年月" * 1000) as data_month,
    "駐車場名称" as parking_name,
    "車両区分" as vehicle_type,
    "値区分" as value_type,
    "値" as value,
    "運営会社" as operator,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_bicycle_parking_usage_saika') }}
