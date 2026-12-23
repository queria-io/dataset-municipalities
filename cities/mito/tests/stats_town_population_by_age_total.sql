{# 時点と年齢階級ごとに、町丁の行の和が全市の行と一致すること（人口・男・女）。 #}

select as_of_date, age_group
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, age_group
having
    sum(population_total) filter (where row_type = '町丁') is distinct from sum(population_total) filter (where row_type = '市')
    or sum(population_male) filter (where row_type = '町丁') is distinct from sum(population_male) filter (where row_type = '市')
    or sum(population_female) filter (where row_type = '町丁') is distinct from sum(population_female) filter (where row_type = '市')
