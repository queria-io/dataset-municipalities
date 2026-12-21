-- Location Analyzer による滞在人口（属性別）
select
    name,
    type,
    year,
    month,
    attribute,
    people_total,
    object_id,
    arcgis_item_id
from {{ ref('stg_people_flow_staying_population_by_attribute') }}
