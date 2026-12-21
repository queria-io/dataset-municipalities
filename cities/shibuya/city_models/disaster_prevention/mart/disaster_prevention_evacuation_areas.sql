-- 避難場所エリア
select
    feature_id,
    evacuation_site_number,
    evacuation_site_name,
    geometry,
    arcgis_item_id
from {{ ref('stg_disaster_prevention_evacuation_areas') }}
