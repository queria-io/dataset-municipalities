{# 町丁別の年齢別人口で、町丁の行と住居表示未決定分の行の和が市の行と、年齢階級ごとに一致すること（人口・男・女）。 #}

select as_of_date, age_group
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, age_group
having sum(population_total) filter (where row_type = '市')
        is distinct from sum(population_total) filter (where row_type <> '市')
    or sum(population_male) filter (where row_type = '市')
        is distinct from sum(population_male) filter (where row_type <> '市')
    or sum(population_female) filter (where row_type = '市')
        is distinct from sum(population_female) filter (where row_type <> '市')
