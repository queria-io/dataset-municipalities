-- Location Analyzer による通行人口（性別）
select
    name,
    type,
    year,
    month,
    time_slot,
    sex,
    people_total,
    object_id,
    arcgis_item_id
from {{ ref('stg_people_flow_passing_population_by_sex') }}
