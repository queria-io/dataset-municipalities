-- 後期高齢者医療保険 被保険者一人あたりの医療費。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "年" as year,
    "被保険者一人あたりの医療費_円_" as medical_cost_per_insured_yen,
    "ObjectId" as object_id,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_health_elderly_medical_costs_per_person') }}
