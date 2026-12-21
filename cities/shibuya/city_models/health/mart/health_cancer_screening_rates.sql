-- がん検診受診率
select
    year,
    screening_rate_percent,
    kind,
    object_id,
    arcgis_item_id
from {{ ref('stg_health_cancer_screening_rates') }}
