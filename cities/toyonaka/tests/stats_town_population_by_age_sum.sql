{# 町丁目別の年齢別人口で、どの行も年齢の和が総数と一致し（人口・男・女）、男 + 女が人口と一致すること。 #}

select as_of_date, row_order
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having sum(population_total) filter (where age_group = '総数')
        is distinct from sum(population_total) filter (where age_group <> '総数')
    or sum(population_male) filter (where age_group = '総数')
        is distinct from sum(population_male) filter (where age_group <> '総数')
    or sum(population_female) filter (where age_group = '総数')
        is distinct from sum(population_female) filter (where age_group <> '総数')
    or count(*) filter (where population_male + population_female is distinct from population_total) > 0
