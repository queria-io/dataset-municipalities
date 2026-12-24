{# 町丁別の年齢別人口で、年齢の区分の和が総数と一致すること（人口・男・女のそれぞれ。差は 0）。 #}

select
    as_of_date,
    row_order,
    sum(population_total) filter (where age_group <> '総数') as ages_total,
    max(population_total) filter (where age_group = '総数') as total
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having sum(population_total) filter (where age_group <> '総数') is distinct from max(population_total) filter (where age_group = '総数')
    or sum(population_male) filter (where age_group <> '総数') is distinct from max(population_male) filter (where age_group = '総数')
    or sum(population_female) filter (where age_group <> '総数') is distinct from max(population_female) filter (where age_group = '総数')
