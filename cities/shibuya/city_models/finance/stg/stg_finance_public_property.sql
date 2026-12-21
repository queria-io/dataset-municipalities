-- 公有財産現在高。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    make_timestamp("データ日" * 1000) as data_date,
    "区分" as division,
    "価格_円_" as value_yen,
    "数量" as quantity,
    "単位" as unit,
    "備考" as notes,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_finance_public_property') }}
