-- ごみ収集量。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "全国地方公共団体コード" as local_government_code,
    "日付" as date,
    "年" as year,
    "月" as month,
    "日" as day,
    "年度_西暦" as fiscal_year,
    "ごみ種類" as garbage_type,
    "ごみ収集量_ton" as garbage_tons,
    "備考" as notes,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_environment_garbage_collection') }}
