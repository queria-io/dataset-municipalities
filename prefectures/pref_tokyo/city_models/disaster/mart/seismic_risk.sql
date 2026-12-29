-- 町丁目ごとの地震の地域危険度（東京都、第9回）
select
    survey_round,
    city_name,
    town_name,
    ground_class,
    building_collapse_risk,
    building_collapse_rank_order,
    building_collapse_rank,
    fire_risk,
    fire_rank_order,
    fire_rank,
    difficulty_coefficient,
    total_risk,
    total_rank_order,
    total_rank,
    geometry
from {{ ref('stg_seismic_risk') }}
order by city_name, town_name
