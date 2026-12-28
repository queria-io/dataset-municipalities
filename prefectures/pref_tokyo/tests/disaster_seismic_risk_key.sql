{# 1行 = 1町丁目であること、全行に境界があること、ランクが 1〜5 であることを確かめる。 #}

select city_name, town_name, 'duplicate' as check_name
from {{ ref('seismic_risk') }}
group by city_name, town_name
having count(*) > 1
union all
select city_name, town_name, 'no geometry' as check_name
from {{ ref('seismic_risk') }}
where geometry is null
union all
select city_name, town_name, 'rank out of range' as check_name
from {{ ref('seismic_risk') }}
where building_collapse_rank not between 1 and 5
   or fire_rank not between 1 and 5
   or total_rank not between 1 and 5
