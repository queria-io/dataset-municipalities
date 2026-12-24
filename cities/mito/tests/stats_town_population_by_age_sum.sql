{# 町丁ごとに、年齢階級の和が総数と一致すること（人口・男・女）。 #}

select as_of_date, street_address
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, street_address
having
    sum(population_total) filter (where age_group <> '総数') is distinct from sum(population_total) filter (where age_group = '総数')
    or sum(population_male) filter (where age_group <> '総数') is distinct from sum(population_male) filter (where age_group = '総数')
    or sum(population_female) filter (where age_group <> '総数') is distinct from sum(population_female) filter (where age_group = '総数')
