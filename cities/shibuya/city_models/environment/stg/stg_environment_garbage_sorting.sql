-- ごみの分別方法一覧。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "全国地方公共団体コード" as local_government_code,
    "No" as row_number,
    "品目_頭文字" as item_initial,
    "品目" as item,
    "分別区分" as sorting_category,
    "注意点" as notes_for_disposal,
    "料金種別" as fee_type,
    "料金" as fee,
    "料金備考" as fee_notes,
    "備考" as notes,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_environment_garbage_sorting') }}
