-- 放置自転車の撤去活動実績。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年度" as fiscal_year,
    "データ月" as data_month,
    "集積所名" as storage_site_name,
    "車両区分" as vehicle_type,
    "値区分" as value_type,
    "値" as value,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_abandoned_bicycle_removals') }}
