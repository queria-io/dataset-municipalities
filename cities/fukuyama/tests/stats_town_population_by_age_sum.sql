{# 町丁別の年齢別人口で、どの行も、5 歳階級と 110歳以上の和が総数と一致すること（人口・男・女）。
   年齢の行の読み落としや、値の読み違いで落ちる。 #}

select
    as_of_date,
    row_order,
    max(street_address) as street_address
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having sum(population_total) filter (where age_group = '総数')
        is distinct from sum(population_total) filter (where age_group <> '総数')
    or sum(population_male) filter (where age_group = '総数')
        is distinct from sum(population_male) filter (where age_group <> '総数')
    or sum(population_female) filter (where age_group = '総数')
        is distinct from sum(population_female) filter (where age_group <> '総数')
