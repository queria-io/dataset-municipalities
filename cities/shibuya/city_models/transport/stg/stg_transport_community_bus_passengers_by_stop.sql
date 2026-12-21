-- ハチ公バスの利用者数。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "全国地方公共団体コード" as local_government_code,
    "年" as year,
    "年度_西暦" as fiscal_year,
    "月" as month,
    "コミュニティバス名" as bus_name,
    "ルート" as route,
    "利用者数" as users,
    "備考" as notes,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_transport_community_bus_passengers_by_stop') }}
