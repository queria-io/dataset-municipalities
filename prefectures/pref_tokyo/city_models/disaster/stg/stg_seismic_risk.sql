{# 町丁目ごとの地域危険度のステージング。数値を型変換し、境界を経緯度（EPSG:6668）にする。
   危険量は棟/ha、順位は 1 が最も危険、ランクは 1（低い）〜5（高い）。 #}

select
    cast(r.survey_round as integer) as survey_round,
    r.city_name,
    r.town_name,
    r.ground_class,
    cast(r.building_collapse_risk as double) as building_collapse_risk,
    cast(r.building_collapse_rank_order as integer) as building_collapse_rank_order,
    cast(r.building_collapse_rank as integer) as building_collapse_rank,
    cast(r.fire_risk as double) as fire_risk,
    cast(r.fire_rank_order as integer) as fire_rank_order,
    cast(r.fire_rank as integer) as fire_rank,
    cast(r.difficulty_coefficient as double) as difficulty_coefficient,
    cast(r.total_risk as double) as total_risk,
    cast(r.total_rank_order as integer) as total_rank_order,
    cast(r.total_rank as integer) as total_rank,
    st_transform(s.geom, 'EPSG:2451', 'EPSG:6668', always_xy := true) as geometry
from {{ ref('raw_seismic_risk') }} as r
left join {{ ref('raw_seismic_risk_shape') }} as s using (shape_id)
