-- Location Analyzer による通行人口（年代別）
select
    name,
    type,
    year,
    month,
    age_group,
    people_total,
    object_id,
    arcgis_item_id
from {{ ref('stg_people_flow_passing_population_by_age') }}
