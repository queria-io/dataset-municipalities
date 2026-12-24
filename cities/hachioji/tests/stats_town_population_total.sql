{# 町丁別の世帯数と人口で、町丁の行の和が市の行と一致すること（世帯数・人口・男・女）。
   町丁の読み落としや重複、値の読み違いで落ちる。 #}

select as_of_date
from {{ ref('stats_town_population') }}
group by as_of_date
having sum(household_total) filter (where row_type = '市')
        is distinct from sum(household_total) filter (where row_type = '町丁')
    or sum(population_total) filter (where row_type = '市')
        is distinct from sum(population_total) filter (where row_type = '町丁')
    or sum(population_male) filter (where row_type = '市')
        is distinct from sum(population_male) filter (where row_type = '町丁')
    or sum(population_female) filter (where row_type = '市')
        is distinct from sum(population_female) filter (where row_type = '町丁')
